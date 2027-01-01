"""정기 리서치 회차 시도 이력 기록 및 지수 백오프 재시도 예약 저장소 모듈"""

from typing import Literal

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.core.operational_log import log_event
from app.modules.tasks.task_history import record_task_status_change
from app.workers.task_leases import TaskLeaseLostError, finish_task_lease


INITIAL_RETRY_DELAY_SECONDS = 30


def finish_research_attempt(
    connection: Connection,
    task_id: str,
    *,
    lease_token: str,
    result_markdown: str | None,
    error_code: str | None,
    retryable: bool,
    search_trace_json: str | None = None,
) -> Literal["completed", "failed", "waiting_retry"] | None:
    """정기 리서치 회차 시도 횟수 증가, 지수 백오프 재시도 예약 또는 최종 종료 처리

    Returns:
        정기 리서치 소속 작업이면 전환된 상태, 일반 명령 작업이면 None

    Raises:
        TaskLeaseLostError: 저장 시점에 작업 임대가 만료·상실된 경우 발생
    """
    lease = {"task_id": task_id, "lease_token": lease_token}
    # 유효한 실행 임대가 있는 정기 리서치 작업에 한해 attempt_count를 원자적으로 증가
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
        # 재시도 지연 시간은 INITIAL_RETRY_DELAY_SECONDS * 2^(attempt - 1) 지수 백오프 적용
        retry_at = run["finished_at"] + INITIAL_RETRY_DELAY_SECONDS * 2 ** (attempt_number - 1)
        updated = connection.execute(
            text("""
                UPDATE tasks
                SET status = 'waiting_retry',
                    search_trace_json = :search_trace_json,
                    lease_token = NULL, lease_expires_at = NULL,
                    lease_model = NULL, lease_seat = NULL
                WHERE task_id = :task_id AND status = 'running'
                    AND lease_token = :lease_token AND lease_expires_at > unixepoch()
                RETURNING task_id
            """),
            {**lease, "search_trace_json": search_trace_json},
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
            search_trace_json=search_trace_json,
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
    log_event(
        "research_retry_scheduled" if outcome == "waiting_retry" else "research_attempt_finished",
        task_id=task_id,
        role_id="researcher",
        attempt=attempt_number,
        status=outcome,
        error_code=error_code,
        retry_at=retry_at,
    )
    return outcome
