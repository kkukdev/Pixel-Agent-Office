from typing import Literal

from sqlalchemy import text
from sqlalchemy.engine import Connection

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


class TaskLeaseLostError(RuntimeError):
    """작업의 실행 임대가 만료됐거나 다른 워커로 넘어갔다."""


def finish_task_lease(
    connection: Connection,
    task_id: str,
    *,
    lease_token: str,
    task_kind: Literal["review", "direct"],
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
                lease_model = NULL
            WHERE task_id = :task_id
                AND status = 'running'
                AND lease_token = :lease_token
                AND lease_expires_at > unixepoch()
                AND (
                    (:task_kind = 'review' AND EXISTS (
                        SELECT 1 FROM github_review_runs WHERE task_id = tasks.task_id
                    ))
                    OR (:task_kind = 'direct' AND EXISTS (
                        SELECT 1 FROM task_commands
                        WHERE task_id = tasks.task_id AND routing_mode = 'direct'
                    ))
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
