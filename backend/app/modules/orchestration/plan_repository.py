"""PM 하위 작업 계획 DAG 검증·등록·선행 의존성 전파 및 부모 완료 집계 저장소 모듈"""

from graphlib import CycleError, TopologicalSorter
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.core.database import engine
from app.core.operational_log import log_event
from app.modules.permissions.permission_repository import expire_task_grants
from app.modules.tasks.task_history import record_task_status_change
from app.modules.tasks.task_repository import insert_command_task


class TaskPlanStep(BaseModel):
    """PM 계획의 단일 하위 단계 정의 스키마"""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    step_key: str = Field(min_length=1, description="이 계획 안에서 단계에 붙이는 고유 이름")
    role_id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    instruction: str = Field(min_length=1)
    depends_on: list[str] = Field(default_factory=list, description="먼저 완료할 단계의 step_key 목록")


class TaskPlanRequest(BaseModel):
    """PM 하위 작업 계획 등록 요청 및 DAG 무결성 검증 스키마"""

    model_config = ConfigDict(extra="forbid")

    steps: list[TaskPlanStep] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_dependencies(self) -> "TaskPlanRequest":
        """단계 키 유일성·존재 여부 및 순환 없는 DAG 선행 관계 검증"""
        dependencies = {step.step_key: step.depends_on for step in self.steps}
        if len(dependencies) != len(self.steps):
            raise ValueError("계획에서 같은 단계 이름을 두 번 사용할 수 없습니다.")

        for prerequisites in dependencies.values():
            unique_prerequisites = set(prerequisites)
            if len(unique_prerequisites) != len(prerequisites):
                raise ValueError("한 단계에서 같은 선행 단계를 두 번 지정할 수 없습니다.")
            if unique_prerequisites - dependencies.keys():
                raise ValueError("이 계획에 존재하는 단계만 선행 단계로 지정할 수 있습니다.")

        try:
            TopologicalSorter(dependencies).prepare()
        except CycleError:
            raise ValueError("서로를 기다리는 순환 선행 관계는 등록할 수 없습니다.") from None

        return self


class PlannedTask(BaseModel):
    """저장된 PM 계획 하위 작업 응답 스키마"""

    task_id: UUID
    role_id: str
    instruction: str
    status: str
    depends_on: list[UUID] = Field(default_factory=list)


def _read_plan(connection: Connection, parent_task_id: str) -> list[PlannedTask]:
    """부모 PM 작업 소속 하위 단계와 선행 작업 ID 목록 조회"""
    rows = connection.execute(
        text("""
            SELECT child.task_id, child.status, command.role_id, command.instruction,
                   dependency.prerequisite_task_id
            FROM tasks AS child
            JOIN task_commands AS command ON command.task_id = child.task_id
            LEFT JOIN task_dependencies AS dependency ON dependency.task_id = child.task_id
            WHERE child.parent_task_id = :parent_task_id
            ORDER BY child.rowid, dependency.prerequisite_task_id
        """),
        {"parent_task_id": parent_task_id},
    ).mappings()

    tasks: dict[str, PlannedTask] = {}
    for row in rows:
        task_id = row["task_id"]
        if task_id not in tasks:
            tasks[task_id] = PlannedTask(
                task_id=UUID(task_id),
                role_id=row["role_id"],
                instruction=row["instruction"],
                status=row["status"],
            )
        if row["prerequisite_task_id"] is not None:
            tasks[task_id].depends_on.append(UUID(row["prerequisite_task_id"]))

    return list(tasks.values())


def read_task_plan(parent_task_id: str) -> list[PlannedTask] | None:
    """`orchestrated` PM 부모 작업 확인 및 하위 작업·선행 관계 목록 조회"""
    with engine.connect() as connection:
        parent = connection.execute(
            text("""
                SELECT 1 FROM task_commands
                WHERE task_id = :task_id AND routing_mode = 'orchestrated'
            """),
            {"task_id": parent_task_id},
        ).scalar()
        if parent is None:
            return None
        return _read_plan(connection, parent_task_id)


def save_task_plan(parent_task_id: str, plan: TaskPlanRequest) -> list[PlannedTask] | None:
    """대기 중인 PM 작업에 수동 계획을 1회 등록하고 생성된 하위 작업 목록 반환"""
    with engine.begin() as connection:
        if not attach_task_plan(connection, parent_task_id, plan):
            return None
        return _read_plan(connection, parent_task_id)


def attach_task_plan(
    connection: Connection,
    parent_task_id: str,
    plan: TaskPlanRequest,
    *,
    lease_token: str | None = None,
) -> bool:
    """수동 등록 또는 유효 PM 임대 트랜잭션에서 하위 작업·의존성 생성 및 부모 슬롯 반환"""
    previous_status = "queued" if lease_token is None else "running"
    # NOT EXISTS(하위 작업) 조건으로 동일 PM 부모에 대한 중복 계획 부착 차단
    parent = connection.execute(
        text("""
            UPDATE tasks
            SET status = 'waiting_children',
                lease_token = NULL,
                lease_expires_at = NULL,
                lease_model = NULL,
                lease_seat = NULL
            WHERE task_id = :task_id
                AND parent_task_id IS NULL
                AND status = :previous_status
                AND (
                    (:lease_token IS NULL AND lease_token IS NULL)
                    OR (lease_token = :lease_token AND lease_expires_at > unixepoch())
                )
                AND EXISTS (
                    SELECT 1 FROM task_commands
                    WHERE task_id = tasks.task_id AND routing_mode = 'orchestrated'
                )
                AND NOT EXISTS (
                    SELECT 1 FROM tasks AS child WHERE child.parent_task_id = tasks.task_id
                )
            RETURNING target_repo_id, permission_mode, web_search_mode
        """),
        {"task_id": parent_task_id, "previous_status": previous_status, "lease_token": lease_token},
    ).mappings().one_or_none()
    if parent is None:
        return False

    record_task_status_change(connection, parent_task_id, previous_status, "waiting_children")
    task_ids: dict[str, str] = {}
    for step in plan.steps:
        task_ids[step.step_key] = insert_command_task(
            connection,
            role_id=step.role_id,
            routing_mode="direct",
            instruction=step.instruction,
            target_repo_id=parent["target_repo_id"],
            permission_mode=parent["permission_mode"],
            web_search_mode=parent["web_search_mode"],
            parent_task_id=parent_task_id,
            status="waiting_dependencies" if step.depends_on else "queued",
        )

    edges = [
        {"task_id": task_ids[step.step_key], "prerequisite_task_id": task_ids[prerequisite]}
        for step in plan.steps
        for prerequisite in step.depends_on
    ]
    if edges:
        connection.execute(
            text("""
                INSERT INTO task_dependencies (task_id, prerequisite_task_id)
                VALUES (:task_id, :prerequisite_task_id)
            """),
            edges,
        )

    return True


def _block_failed_dependents(connection: Connection, parent_task_id: str) -> None:
    """실패·차단·취소된 선행 단계에 연쇄 의존하는 후속 하위 작업들을 차단(`blocked`) 전환"""
    # WITH RECURSIVE CTE로 다단계 후속 의존 그래프 전체에 prerequisite_failed 전파
    blocked_ids = connection.execute(
        text("""
            WITH RECURSIVE blocked(task_id) AS (
                SELECT task_id FROM tasks
                WHERE parent_task_id = :parent_task_id AND status IN ('failed', 'blocked', 'cancelled')
                UNION
                SELECT dependency.task_id
                FROM blocked
                JOIN task_dependencies AS dependency ON dependency.prerequisite_task_id = blocked.task_id
                JOIN tasks AS child ON child.task_id = dependency.task_id
                WHERE child.parent_task_id = :parent_task_id AND child.status = 'waiting_dependencies'
            )
            UPDATE tasks
            SET status = 'blocked', error_code = 'prerequisite_failed'
            WHERE status = 'waiting_dependencies' AND task_id IN (SELECT task_id FROM blocked)
            RETURNING task_id
        """),
        {"parent_task_id": parent_task_id},
    ).scalars().all()
    for task_id in blocked_ids:
        record_task_status_change(connection, task_id, "waiting_dependencies", "blocked")
        log_event("pm_step_blocked", task_id=task_id, status="blocked", error_code="prerequisite_failed")


def _enqueue_ready_steps(connection: Connection, parent_task_id: str) -> None:
    """모든 선행 단계가 완료(`completed`)된 의존 대기 하위 작업을 실행 대기열(`queued`)로 전환"""
    ready_ids = connection.execute(
        text("""
            UPDATE tasks
            SET status = 'queued'
            WHERE parent_task_id = :parent_task_id AND status = 'waiting_dependencies'
                AND NOT EXISTS (
                    SELECT 1
                    FROM task_dependencies AS dependency
                    JOIN tasks AS prerequisite ON prerequisite.task_id = dependency.prerequisite_task_id
                    WHERE dependency.task_id = tasks.task_id AND prerequisite.status != 'completed'
                )
            RETURNING task_id
        """),
        {"parent_task_id": parent_task_id},
    ).scalars().all()
    for task_id in ready_ids:
        record_task_status_change(connection, task_id, "waiting_dependencies", "queued")


def _finalize_parent_if_complete(connection: Connection, parent_task_id: str) -> None:
    """모든 하위 작업 종료 시 단계별 결과를 취합해 부모 PM 작업 완료 또는 실패 확정"""
    children = connection.execute(
        text("""
            SELECT child.status, child.result_markdown, child.error_code, command.role_id
            FROM tasks AS child
            JOIN task_commands AS command ON command.task_id = child.task_id
            WHERE child.parent_task_id = :parent_task_id
            ORDER BY child.rowid
        """),
        {"parent_task_id": parent_task_id},
    ).mappings().all()
    if not children or any(
        child["status"] not in {"completed", "failed", "blocked", "cancelled"} for child in children
    ):
        return

    status = "completed" if all(child["status"] == "completed" for child in children) else "failed"
    sections = [
        f"## {number}. {child['role_id']} · {child['status']}\n\n"
        f"{child['result_markdown'] or child['error_code'] or child['status']}"
        for number, child in enumerate(children, start=1)
    ]

    connection.execute(
        text("""
            UPDATE tasks
            SET status = :status, result_markdown = :result_markdown, error_code = :error_code
            WHERE task_id = :parent_task_id AND status = 'waiting_children'
        """),
        {
            "parent_task_id": parent_task_id,
            "status": status,
            "result_markdown": "\n\n".join(sections),
            "error_code": "pm_step_failed" if status == "failed" else None,
        },
    )
    expire_task_grants(connection, parent_task_id)
    record_task_status_change(connection, parent_task_id, "waiting_children", status)
    log_event(
        "pm_plan_completed",
        task_id=parent_task_id,
        role_id="pm",
        status=status,
        error_code="pm_step_failed" if status == "failed" else None,
    )


def advance_task_plan(connection: Connection, parent_task_id: str) -> None:
    """하위 작업 종료 트랜잭션 내에서 연쇄 차단·준비 단계 활성화·부모 완료 집계 순차 실행"""
    parent_status = connection.execute(
        text("SELECT status FROM tasks WHERE task_id = :parent_task_id"),
        {"parent_task_id": parent_task_id},
    ).scalar()
    if parent_status != "waiting_children":
        return

    _block_failed_dependents(connection, parent_task_id)
    _enqueue_ready_steps(connection, parent_task_id)
    _finalize_parent_if_complete(connection, parent_task_id)
