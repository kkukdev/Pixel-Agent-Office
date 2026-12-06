from json import dumps
from typing import Literal

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.agent_settings import AgentRole, AgentSeat
from app.database import engine
from app.tasks.permission_repository import expire_task_grants
from app.tasks.task_history import record_task_status_change


TASK_LEASE_SECONDS = 3600

# 실행기의 종류와 관계없이 유효한 실행 임대를 같은 기준으로 집계한다.
# 모델 ID를 기록하기 전의 실행 임대는 보수적으로 모든 모델의 실행 수에 포함한다.
RUN_SLOT_AVAILABLE = """
    SELECT COUNT(*) < :max_concurrent_tasks
        AND COUNT(CASE
            WHEN COALESCE(active_command.role_id,
                CASE WHEN active_review.task_id IS NOT NULL THEN 'developer' END
            ) = :role_id THEN 1
        END) < COALESCE(:max_role_parallel_runs, :max_concurrent_tasks)
        AND COUNT(CASE
            WHEN active_task.lease_model = :model OR active_task.lease_model IS NULL THEN 1
        END) < COALESCE(:max_model_parallel_runs, :max_concurrent_tasks)
    FROM tasks AS active_task
    LEFT JOIN github_review_runs AS active_review ON active_review.task_id = active_task.task_id
    LEFT JOIN task_commands AS active_command ON active_command.task_id = active_task.task_id
    WHERE active_task.status = 'running'
        AND active_task.lease_token IS NOT NULL
        AND active_task.lease_expires_at > unixepoch()
"""

# 좌석 선택과 임대 점유가 같은 UPDATE 안에서 이루어진다.
AVAILABLE_LEASE_SEAT = """
    SELECT candidate.value
    FROM json_each(:seat_candidates) AS candidate
    WHERE NOT EXISTS (
        SELECT 1 FROM tasks AS active_task
        WHERE active_task.status = 'running'
            AND active_task.lease_token IS NOT NULL
            AND active_task.lease_expires_at > unixepoch()
            AND json_extract(active_task.lease_seat, '$.seat_id') = json_extract(candidate.value, '$.seat_id')
    )
    ORDER BY CAST(candidate.key AS INTEGER)
    LIMIT 1
"""


class LeasedOfficeSeat(AgentSeat):
    role_id: str
    role_label: str


def seat_candidates(role: AgentRole | None) -> str | None:
    """역할의 좌석을 설정 순서대로 작업 점유 후보에 넣는다."""
    if role is None:
        return None
    return dumps([
        {**seat.model_dump(), "role_id": role.role_id, "role_label": role.label}
        for seat in role.seats
    ])


def read_leased_office_seats() -> list[LeasedOfficeSeat]:
    """오피스에 적용할 유효한 임대의 좌석과 외형을 읽는다."""
    with engine.connect() as connection:
        rows = connection.execute(text("""
            SELECT lease_seat
            FROM tasks
            WHERE status = 'running'
                AND lease_token IS NOT NULL
                AND lease_expires_at > unixepoch()
                AND lease_seat IS NOT NULL
        """)).scalars()
        return [LeasedOfficeSeat.model_validate_json(row) for row in rows]


class TaskLeaseLostError(RuntimeError):
    """작업의 실행 임대가 만료됐거나 다른 워커로 넘어갔다."""


def extend_task_lease(task_id: str, *, lease_token: str, minimum_seconds: int) -> None:
    """현재 워커가 점유 중인 유효한 임대에 최소 실행 시간을 확보한다."""
    with engine.begin() as connection:
        updated = connection.execute(text("""
            UPDATE tasks
            SET lease_expires_at = MAX(lease_expires_at, unixepoch() + :minimum_seconds)
            WHERE task_id = :task_id AND status = 'running' AND lease_token = :lease_token
                AND lease_expires_at > unixepoch()
            RETURNING task_id
        """), {
            "task_id": task_id,
            "lease_token": lease_token,
            "minimum_seconds": minimum_seconds,
        }).scalar_one_or_none()
        if updated is None:
            raise TaskLeaseLostError("실행 임대를 잃어 모델 요청을 시작할 수 없습니다.")


def switch_task_lease_model(task_id: str, *, lease_token: str, model: str, limit: int) -> bool:
    """유효한 작업의 역할과 좌석을 유지한 채 예비 모델의 실행 자리를 확보한다."""
    with engine.begin() as connection:
        updated = connection.execute(text("""
            UPDATE tasks SET lease_model = :model
            WHERE task_id = :task_id AND status = 'running' AND lease_token = :lease_token
                AND lease_expires_at > unixepoch()
                AND (
                    SELECT COUNT(*) FROM tasks AS active
                    WHERE active.task_id != :task_id AND active.status = 'running'
                        AND active.lease_token IS NOT NULL AND active.lease_expires_at > unixepoch()
                        AND (active.lease_model = :model OR active.lease_model IS NULL)
                ) < :limit
            RETURNING task_id
        """), {"task_id": task_id, "lease_token": lease_token, "model": model, "limit": limit}).scalar_one_or_none()
        return updated is not None


def finish_task_lease(
    connection: Connection,
    task_id: str,
    *,
    lease_token: str,
    task_kind: Literal["review", "direct", "orchestrated"],
    result_markdown: str | None,
    error_code: str | None,
) -> bool:
    """유효한 임대를 가진 작업의 결과와 상태 이력을 같은 트랜잭션에 저장한다."""
    if (result_markdown is None) == (error_code is None):
        raise ValueError("작업 결과와 오류 코드 중 하나만 지정해야 합니다.")

    status = "completed" if error_code is None else "failed"
    updated_task_id = connection.execute(
        text("""
            UPDATE tasks
            SET status = :status,
                result_markdown = :result_markdown,
                error_code = :error_code,
                lease_token = NULL,
                lease_expires_at = NULL,
                lease_model = NULL,
                lease_seat = NULL
            WHERE task_id = :task_id
                AND status = 'running'
                AND lease_token = :lease_token
                AND lease_expires_at > unixepoch()
                AND (
                    (:task_kind = 'review' AND EXISTS (
                        SELECT 1 FROM github_review_runs WHERE task_id = tasks.task_id
                    ))
                    OR EXISTS (
                        SELECT 1 FROM task_commands
                        WHERE task_id = tasks.task_id AND routing_mode = :task_kind
                    )
                )
            RETURNING task_id
        """),
        {
            "task_id": task_id,
            "task_kind": task_kind,
            "status": status,
            "result_markdown": result_markdown,
            "error_code": error_code,
            "lease_token": lease_token,
        },
    ).scalar_one_or_none()
    if updated_task_id is None:
        return False

    expire_task_grants(connection, task_id)
    record_task_status_change(connection, task_id, "running", status)
    return True
