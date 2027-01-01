"""역할 명령 작업 점유·만료 임대 복구·선행 단계 결과 조회 저장소 모듈"""

from dataclasses import dataclass
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.modules.agents.agent_settings import AgentRole
from app.modules.orchestration.handoff_repository import read_step_handoffs
from app.modules.research.search_settings import WebSearchMode
from app.modules.tasks.task_history import record_task_status_change
from app.workers.task_leases import AVAILABLE_LEASE_SEAT, RUN_SLOT_AVAILABLE, TASK_LEASE_SECONDS, seat_candidates
from app.modules.tasks.task_repository import CommandRoutingMode
from app.modules.permissions.tool_permissions import DEFAULT_PERMISSION_MODE, PermissionMode


FIXTURE_COMMAND_INSTRUCTION = "poc:fixture-read"
SUBSCRIPTION_LEASE_PREFIX = "subscription-cli:"


@dataclass(frozen=True)
class RuntimeCommandTarget:
    """큐에서 읽은 단일 직접 명령의 작업·역할·프로젝트 경계"""

    task_id: str
    role_id: str
    repo_id: int | None
    parent_task_id: str | None = None


def read_runtime_command_target(connection: Connection, task_id: str) -> RuntimeCommandTarget | None:
    """실행 프로필을 적용할 수 있는 대기 중 독립 직접 명령만 조회"""
    row = connection.execute(text("""
        SELECT tasks.task_id, command.role_id, tasks.target_repo_id
        FROM tasks JOIN task_commands AS command USING (task_id)
        WHERE tasks.task_id = :task_id AND tasks.status = 'queued' AND tasks.parent_task_id IS NULL
            AND command.routing_mode = 'direct' AND command.instruction != :fixture_instruction
            AND NOT EXISTS (SELECT 1 FROM research_schedule_runs WHERE task_id = tasks.task_id)
    """), {"task_id": task_id, "fixture_instruction": FIXTURE_COMMAND_INSTRUCTION}).one_or_none()
    return RuntimeCommandTarget(*row) if row is not None else None


@dataclass(frozen=True)
class ClaimedCommandTask:
    """실행 임대를 획득한 역할 명령 작업 스냅샷"""

    task_id: str
    lease_token: str
    instruction: str
    routing_mode: CommandRoutingMode
    parent_task_id: str | None
    permission_mode: PermissionMode = DEFAULT_PERMISSION_MODE
    web_search_mode: WebSearchMode | None = None
    lease_expires_at: int | None = None


def claim_next_command_task(
    connection: Connection,
    *,
    role_id: str,
    model: str,
    max_concurrent_tasks: int,
    max_role_parallel_runs: int,
    max_model_parallel_runs: int | None,
    seat_role: AgentRole | None = None,
    fixture_task_id: str | None = None,
    runtime_target: RuntimeCommandTarget | None = None,
    subscription: bool = False,
) -> ClaimedCommandTask | None:
    """빈 좌석과 실행 한도 내에서 일반 또는 명시적으로 지정한 명령 한 건 점유"""
    lease_token = str(uuid4())
    # 선택 저장과 일반 명령 점유의 경쟁에도 지정된 실행기를 건너뛰지 않도록 SQL에서 차단
    runtime_filter = """
        AND candidate.task_id = :runtime_task_id AND candidate.target_repo_id IS :runtime_repo_id
        AND candidate.status = 'queued' AND command.routing_mode = 'direct'
        AND (candidate.parent_task_id IS NULL OR EXISTS (
            SELECT 1 FROM pm_plan_snapshots AS plan
            JOIN task_runtime_choices AS choice ON choice.task_id = candidate.task_id
            WHERE plan.parent_task_id = candidate.parent_task_id
        ))
        AND command.instruction != :fixture_instruction AND research_run.task_id IS NULL
        AND NOT EXISTS (SELECT 1 FROM runtime_runs WHERE task_id = candidate.task_id)
    """ if runtime_target is not None else """
        AND NOT EXISTS (SELECT 1 FROM task_runtime_choices WHERE task_id = candidate.task_id)
    """
    # MATERIALIZED CTE로 빈 좌석과 실행 가능 1순위 후보(선행 완료·재시도 시각 도래)를 고정해 단일 UPDATE로 원자적 점유
    row = connection.execute(
        text(f"""
            WITH free_seat AS MATERIALIZED ({AVAILABLE_LEASE_SEAT}),
            next_command AS MATERIALIZED (
                SELECT candidate.task_id, candidate.status
                FROM tasks AS candidate
                JOIN task_commands AS command ON command.task_id = candidate.task_id
                LEFT JOIN research_schedule_runs AS research_run ON research_run.task_id = candidate.task_id
                WHERE (candidate.status = 'queued' OR (
                        candidate.status = 'waiting_retry' AND research_run.next_retry_at <= unixepoch()
                    ))
                    AND command.role_id = :role_id
                    {runtime_filter}
                    AND (:fixture_task_id IS NULL OR (
                        candidate.task_id = :fixture_task_id
                        AND candidate.status = 'queued'
                        AND candidate.parent_task_id IS NULL
                        AND candidate.target_repo_id IS NULL
                        AND command.routing_mode = 'direct'
                        AND command.instruction = :fixture_instruction
                        AND research_run.task_id IS NULL
                    ))
                    AND (candidate.parent_task_id IS NULL OR EXISTS (
                        SELECT 1 FROM tasks AS parent
                        WHERE parent.task_id = candidate.parent_task_id AND parent.status = 'waiting_children'
                    ))
                    AND NOT EXISTS (
                        SELECT 1
                        FROM task_dependencies AS dependency
                        JOIN tasks AS prerequisite ON prerequisite.task_id = dependency.prerequisite_task_id
                        LEFT JOIN pm_plan_snapshots AS plan ON plan.parent_task_id = candidate.parent_task_id
                        LEFT JOIN pm_task_handoffs AS handoff ON handoff.parent_task_id = plan.parent_task_id
                            AND handoff.to_task_id = dependency.task_id AND handoff.from_task_id = dependency.prerequisite_task_id
                        WHERE dependency.task_id = candidate.task_id AND (
                            prerequisite.status != 'completed' OR (plan.parent_task_id IS NOT NULL AND handoff.message_id IS NULL)
                        )
                    )
                ORDER BY candidate.priority DESC, candidate.created_at, candidate.task_id
                LIMIT 1
            )
            UPDATE tasks
            SET status = 'running',
                lease_token = :lease_token,
                lease_expires_at = unixepoch() + :lease_seconds,
                lease_model = :model,
                lease_seat = (SELECT value FROM free_seat)
            WHERE task_id = (SELECT task_id FROM next_command)
                AND status = (SELECT status FROM next_command)
                AND ({RUN_SLOT_AVAILABLE})
                AND (NOT :subscription OR NOT EXISTS (
                    SELECT 1 FROM tasks AS active_cli
                    WHERE active_cli.status = 'running' AND active_cli.lease_expires_at > unixepoch()
                        AND active_cli.lease_model LIKE :subscription_model
                ))
                AND (:seat_candidates IS NULL OR EXISTS (SELECT 1 FROM free_seat))
            RETURNING task_id, parent_task_id, permission_mode, web_search_mode, lease_expires_at,
                      (SELECT status FROM next_command) AS previous_status
        """),
        {
            "lease_token": lease_token,
            "lease_seconds": TASK_LEASE_SECONDS,
            "role_id": role_id,
            "fixture_task_id": fixture_task_id,
            "fixture_instruction": FIXTURE_COMMAND_INSTRUCTION,
            "runtime_task_id": runtime_target.task_id if runtime_target is not None else None,
            "runtime_repo_id": runtime_target.repo_id if runtime_target is not None else None,
            "subscription": subscription,
            "subscription_model": f"{SUBSCRIPTION_LEASE_PREFIX}%",
            "model": model,
            "max_concurrent_tasks": max_concurrent_tasks,
            "max_role_parallel_runs": max_role_parallel_runs,
            "max_model_parallel_runs": max_model_parallel_runs,
            "seat_candidates": seat_candidates(seat_role),
        },
    ).mappings().one_or_none()
    if row is None:
        return None

    command = connection.execute(
        text("SELECT instruction, routing_mode FROM task_commands WHERE task_id = :task_id"),
        {"task_id": row["task_id"]},
    ).mappings().one()
    if row["previous_status"] == "waiting_retry":
        connection.execute(
            text("UPDATE research_schedule_runs SET next_retry_at = NULL WHERE task_id = :task_id"),
            {"task_id": row["task_id"]},
        )
    record_task_status_change(connection, row["task_id"], row["previous_status"], "running")
    return ClaimedCommandTask(
        task_id=row["task_id"],
        lease_token=lease_token,
        instruction=command["instruction"],
        routing_mode=command["routing_mode"],
        parent_task_id=row["parent_task_id"],
        permission_mode=row["permission_mode"],
        web_search_mode=row["web_search_mode"],
        lease_expires_at=row["lease_expires_at"],
    )


def requeue_expired_command_tasks(
    connection: Connection,
    role_id: str,
    *,
    recovered_task_ids: list[str] | None = None,
) -> None:
    """지정 역할의 임대 만료 명령 작업을 대기열(`queued`)로 복구 및 상태 이력 기록"""
    task_ids = connection.execute(
        text("""
            UPDATE tasks
            SET status = 'queued',
                lease_token = NULL,
                lease_expires_at = NULL,
                lease_model = NULL,
                lease_seat = NULL
            WHERE status = 'running'
                AND lease_expires_at <= unixepoch()
                AND (lease_model IS NULL OR lease_model NOT LIKE :subscription_model)
                AND NOT EXISTS (SELECT 1 FROM task_runtime_choices WHERE task_id = tasks.task_id)
                AND NOT EXISTS (SELECT 1 FROM runtime_runs WHERE task_id = tasks.task_id)
                AND EXISTS (
                    SELECT 1 FROM task_commands
                    WHERE task_id = tasks.task_id AND role_id = :role_id
                )
            RETURNING task_id
        """),
        {"role_id": role_id, "subscription_model": f"{SUBSCRIPTION_LEASE_PREFIX}%"},
    ).scalars().all()
    for task_id in task_ids:
        record_task_status_change(connection, task_id, "running", "queued")
    if recovered_task_ids is not None:
        recovered_task_ids.extend(task_ids)


def read_prerequisite_results(connection: Connection, task_id: str, *, snapshot_parent: str | None = None) -> list[str]:
    """고정 계획은 인계 산출물, 기존 계획은 선행 결과를 등록 순서대로 조회"""
    if snapshot_parent is not None:
        return [handoff.summary for handoff in read_step_handoffs(connection, snapshot_parent, task_id)]
    return list(connection.execute(
        text("""
            SELECT prerequisite.result_markdown
            FROM task_dependencies AS dependency
            JOIN tasks AS prerequisite ON prerequisite.task_id = dependency.prerequisite_task_id
            WHERE dependency.task_id = :task_id
                AND prerequisite.status = 'completed'
                AND prerequisite.result_markdown IS NOT NULL
            ORDER BY prerequisite.rowid
        """),
        {"task_id": task_id},
    ).scalars())
