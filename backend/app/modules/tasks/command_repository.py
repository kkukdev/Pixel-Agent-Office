"""역할 명령 작업 점유·만료 임대 복구·선행 단계 결과 조회 저장소 모듈"""

from dataclasses import dataclass
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.modules.agents.agent_settings import AgentRole
from app.modules.research.search_settings import WebSearchMode
from app.modules.tasks.task_history import record_task_status_change
from app.workers.task_leases import AVAILABLE_LEASE_SEAT, RUN_SLOT_AVAILABLE, TASK_LEASE_SECONDS, seat_candidates
from app.modules.tasks.task_repository import CommandRoutingMode
from app.modules.permissions.tool_permissions import DEFAULT_PERMISSION_MODE, PermissionMode


FIXTURE_COMMAND_INSTRUCTION = "poc:fixture-read"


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
) -> ClaimedCommandTask | None:
    """빈 좌석과 실행 한도 내 명령 한 건 점유, fixture ID 지정 시 해당 테스트 명령만 허용"""
    lease_token = str(uuid4())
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
                        WHERE dependency.task_id = candidate.task_id AND prerequisite.status != 'completed'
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
                AND (:seat_candidates IS NULL OR EXISTS (SELECT 1 FROM free_seat))
            RETURNING task_id, parent_task_id, permission_mode, web_search_mode,
                      (SELECT status FROM next_command) AS previous_status
        """),
        {
            "lease_token": lease_token,
            "lease_seconds": TASK_LEASE_SECONDS,
            "role_id": role_id,
            "fixture_task_id": fixture_task_id,
            "fixture_instruction": FIXTURE_COMMAND_INSTRUCTION,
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
                AND EXISTS (
                    SELECT 1 FROM task_commands
                    WHERE task_id = tasks.task_id AND role_id = :role_id
                )
            RETURNING task_id
        """),
        {"role_id": role_id},
    ).scalars().all()
    for task_id in task_ids:
        record_task_status_change(connection, task_id, "running", "queued")
    if recovered_task_ids is not None:
        recovered_task_ids.extend(task_ids)


def read_prerequisite_results(connection: Connection, task_id: str) -> list[str]:
    """완료된 선행 단계들의 결과 마크다운을 등록 순서(`rowid`)대로 조회"""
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
