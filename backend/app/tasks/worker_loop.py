import signal
import sys
from collections.abc import Callable
from time import sleep
from types import FrameType
from typing import Literal

from app.tasks.task_leases import TaskLeaseLostError


POLL_INTERVAL_SECONDS = 2


def watch_tasks(
    label: str,
    run_next: Callable[[], tuple[str, Literal["completed", "failed"]] | None],
) -> int:
    """대기 작업을 계속 확인하고 종료 요청이 오면 진행 중인 작업을 마친다."""
    stop_requested = False

    def request_stop(_signum: int, _frame: FrameType | None) -> None:
        nonlocal stop_requested
        stop_requested = True

    previous_sigint = signal.signal(signal.SIGINT, request_stop)
    previous_sigterm = signal.signal(signal.SIGTERM, request_stop)
    try:
        print(f"{label} 워커를 시작했습니다. Ctrl+C로 종료할 수 있습니다.", flush=True)
        while not stop_requested:
            try:
                result = run_next()
            except TaskLeaseLostError as error:
                print(str(error), file=sys.stderr, flush=True)
                continue

            if result is None:
                if not stop_requested:
                    sleep(POLL_INTERVAL_SECONDS)
                continue

            task_id, status = result
            print(f"{task_id} {status}", flush=True)
    finally:
        signal.signal(signal.SIGTERM, previous_sigterm)
        signal.signal(signal.SIGINT, previous_sigint)

    print(f"{label} 워커를 종료했습니다.", flush=True)
    return 0
