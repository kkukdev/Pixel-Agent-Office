import signal
from collections.abc import Callable
from time import sleep
from types import FrameType
from uuid import uuid4

from app.operational_log import log_event, worker_run_id
from app.tasks.task_leases import TaskLeaseLostError


POLL_INTERVAL_SECONDS = 2


def watch_tasks(
    worker: str,
    run_next: Callable[[], tuple[str, str] | None],
) -> int:
    """대기 작업을 계속 확인하고 종료 요청이 오면 진행 중인 작업을 마친다."""
    stop_requested = False

    def request_stop(_signum: int, _frame: FrameType | None) -> None:
        nonlocal stop_requested
        stop_requested = True

    previous_sigint = signal.signal(signal.SIGINT, request_stop)
    previous_sigterm = signal.signal(signal.SIGTERM, request_stop)
    run_context = worker_run_id.set(str(uuid4()))
    try:
        log_event("worker_started", worker=worker)
        while not stop_requested:
            try:
                result = run_next()
            except TaskLeaseLostError:
                log_event("worker_lease_lost", worker=worker, error_code="lease_lost")
                continue

            if result is None and not stop_requested:
                sleep(POLL_INTERVAL_SECONDS)
        log_event("worker_stopped", worker=worker)
        return 0
    except Exception as error:
        log_event("worker_failed", worker=worker, error_type=type(error).__name__)
        return 1
    finally:
        worker_run_id.reset(run_context)
        signal.signal(signal.SIGTERM, previous_sigterm)
        signal.signal(signal.SIGINT, previous_sigint)
