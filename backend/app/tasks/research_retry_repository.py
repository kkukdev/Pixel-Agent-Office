from typing import Literal

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.tasks.task_history import record_task_status_change
from app.tasks.task_leases import TaskLeaseLostError, finish_task_lease


INITIAL_RETRY_DELAY_SECONDS = 30


def finish_research_attempt(
    connection: Connection,
    task_id: str,
    *,
    lease_token: str,
    result_markdown: str | None,
    error_code: str | None,
    retryable: bool,
) -> Literal["completed", "failed", "waiting_retry"] | None:
    """예약 회차의 결과를 기록하고 같은 작업을 재시도하거나 종료한다."""
    lease = {"task_id": task_id, "lease_token": lease_token}
    run = connection.execute(
        text("""
            UPDATE research_schedule_runs
            SET attempt_count = attempt_count + 1
            WHERE task_id = :task_id
                AND EXISTS (
                    SELECT 1 FROM tasks
                    WHERE task_id = :task_id AND status = 'running'
                        AND lease_token = :lease_token AND lease_expires_at > unixepoch()
                )
            RETURNING attempt_count, max_retries, unixepoch() AS finished_at
        """),
        lease,
    ).mappings().one_or_none()
    if run is None:
        return None

    attempt_number = run["attempt_count"]
    retry_at = None
    if error_code is not None and retryable and attempt_number <= run["max_retries"]:
        retry_at = run["finished_at"] + INITIAL_RETRY_DELAY_SECONDS * 2 ** (attempt_number - 1)
        updated = connection.execute(
            text("""
                UPDATE tasks
                SET status = 'waiting_retry', lease_token = NULL, lease_expires_at = NULL,
                    lease_model = NULL, lease_seat = NULL
                WHERE task_id = :task_id AND status = 'running'
                    AND lease_token = :lease_token AND lease_expires_at > unixepoch()
                RETURNING task_id
            """),
            lease,
        ).scalar_one_or_none()
        if updated is None:
            raise TaskLeaseLostError("리서치 실행 임대를 잃어 재시도를 저장하지 못했습니다.")

        connection.execute(
            text("UPDATE research_schedule_runs SET next_retry_at = :retry_at WHERE task_id = :task_id"),
            {"retry_at": retry_at, "task_id": task_id},
        )
        record_task_status_change(connection, task_id, "running", "waiting_retry")
        outcome = "waiting_retry"
    else:
        if not finish_task_lease(
            connection, task_id, lease_token=lease_token, task_kind="direct",
            result_markdown=result_markdown, error_code=error_code,
        ):
            raise TaskLeaseLostError("리서치 실행 임대를 잃어 결과를 저장하지 못했습니다.")
        outcome = "completed" if error_code is None else "failed"

    connection.execute(
        text("""
            INSERT INTO research_run_attempts
                (task_id, attempt_number, finished_at, error_code, retry_at)
            VALUES (:task_id, :attempt_number, :finished_at, :error_code, :retry_at)
        """),
        {
            "task_id": task_id,
            "attempt_number": attempt_number,
            "finished_at": run["finished_at"],
            "error_code": error_code,
            "retry_at": retry_at,
        },
    )
    return outcome
