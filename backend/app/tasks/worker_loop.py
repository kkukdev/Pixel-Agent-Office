import signal
from collections.abc import Callable, Generator
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from contextlib import contextmanager
from contextvars import copy_context
from threading import Event, current_thread, main_thread
from time import monotonic, sleep
from types import FrameType
from typing import TypeVar
from uuid import uuid4

from app.operational_log import log_event, worker_run_id
from app.tasks.task_leases import TaskLeaseLostError


POLL_INTERVAL_SECONDS = 2
DEFAULT_MAX_WORKERS = 15
_STOP_CHECK_INTERVAL_SECONDS = 0.2

ClaimedTaskT = TypeVar("ClaimedTaskT")


@contextmanager
def _install_stop_handlers(on_stop: Callable[[int, FrameType | None], None]) -> Generator[None]:
    """메인 스레드에서 실행 중일 때만 SIGINT·SIGTERM 종료 핸들러를 등록하고 복원한다."""
    if current_thread() is not main_thread():
        yield
        return

    previous_sigint = signal.signal(signal.SIGINT, on_stop)
    previous_sigterm = signal.signal(signal.SIGTERM, on_stop)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, previous_sigterm)
        signal.signal(signal.SIGINT, previous_sigint)


def _wait_until_next_poll(
    poll_interval_seconds: float,
    should_stop: Callable[[], bool],
    stop_event: Event | None,
) -> None:
    """종료 요청을 주기적으로 확인하며 다음 폴링 시각까지 대기한다."""
    wait_until = monotonic() + poll_interval_seconds
    while not should_stop():
        remaining = wait_until - monotonic()
        if remaining <= 0:
            return
        slice_seconds = min(remaining, _STOP_CHECK_INTERVAL_SECONDS)
        if stop_event is not None:
            if stop_event.wait(slice_seconds):
                return
        else:
            sleep(slice_seconds)


def watch_tasks(
    worker: str,
    run_next: Callable[[], tuple[str, str] | None],
) -> int:
    """대기 작업을 계속 확인하고 종료 요청이 오면 진행 중인 작업을 마친다."""
    stop_requested = False

    def request_stop(_signum: int, _frame: FrameType | None) -> None:
        nonlocal stop_requested
        stop_requested = True

    run_context = worker_run_id.set(str(uuid4()))
    try:
        with _install_stop_handlers(request_stop):
            log_event("worker_started", worker=worker)
            while not stop_requested:
                try:
                    result = run_next()
                except TaskLeaseLostError:
                    log_event("worker_lease_lost", worker=worker, error_code="lease_lost")
                    continue

                if result is None and not stop_requested:
                    _wait_until_next_poll(POLL_INTERVAL_SECONDS, lambda: stop_requested, None)
            log_event("worker_stopped", worker=worker)
            return 0
    except Exception as error:
        log_event("worker_failed", worker=worker, error_type=type(error).__name__)
        return 1
    finally:
        worker_run_id.reset(run_context)


def watch_parallel_tasks(
    worker: str,
    claim_next: Callable[[], ClaimedTaskT | None],
    execute_claimed: Callable[[ClaimedTaskT], tuple[str, str] | None],
    *,
    max_workers: int = DEFAULT_MAX_WORKERS,
    poll_interval_seconds: float = POLL_INTERVAL_SECONDS,
    stop_event: Event | None = None,
) -> int:
    """점유와 실행을 분리해 여러 작업을 병렬 처리하고 종료 시 진행 중 작업 완료를 기다린다."""
    if max_workers < 1:
        raise ValueError("max_workers는 1 이상이어야 합니다.")
    if poll_interval_seconds <= 0:
        raise ValueError("poll_interval_seconds는 0보다 커야 합니다.")

    stop_requested = False

    def request_stop(_signum: int, _frame: FrameType | None) -> None:
        nonlocal stop_requested
        stop_requested = True

    def should_stop() -> bool:
        return stop_requested or (stop_event is not None and stop_event.is_set())

    run_context = worker_run_id.set(str(uuid4()))
    try:
        with _install_stop_handlers(request_stop):
            log_event("worker_started", worker=worker)
            in_flight: set[Future[tuple[str, str] | None]] = set()
            failed = False

            def consume_completed(completed: set[Future[tuple[str, str] | None]]) -> bool:
                """완료된 Future를 회수하고 복구 불가능한 오류가 있었는지 반환한다."""
                has_fatal_error = False
                for future in completed:
                    in_flight.discard(future)
                    try:
                        future.result()
                    except TaskLeaseLostError:
                        log_event("worker_lease_lost", worker=worker, error_code="lease_lost")
                    except Exception as error:
                        log_event("worker_failed", worker=worker, error_type=type(error).__name__)
                        has_fatal_error = True
                return has_fatal_error

            with ThreadPoolExecutor(
                max_workers=max_workers,
                thread_name_prefix=f"worker-{worker}",
            ) as executor:
                try:
                    while not should_stop() and not failed:
                        done = {future for future in in_flight if future.done()}
                        if done and consume_completed(done):
                            failed = True
                            break

                        while not should_stop() and not failed and len(in_flight) < max_workers:
                            try:
                                claimed = claim_next()
                            except TaskLeaseLostError:
                                log_event("worker_lease_lost", worker=worker, error_code="lease_lost")
                                continue
                            except Exception as error:
                                log_event("worker_failed", worker=worker, error_type=type(error).__name__)
                                failed = True
                                break

                            if claimed is None:
                                break

                            context = copy_context()
                            in_flight.add(executor.submit(context.run, execute_claimed, claimed))

                            done = {future for future in in_flight if future.done()}
                            if done and consume_completed(done):
                                failed = True
                                break

                        if should_stop() or failed:
                            break

                        if in_flight:
                            if len(in_flight) >= max_workers:
                                while in_flight and not should_stop():
                                    done, _ = wait(
                                        in_flight,
                                        timeout=_STOP_CHECK_INTERVAL_SECONDS,
                                        return_when=FIRST_COMPLETED,
                                    )
                                    if done:
                                        if consume_completed(done):
                                            failed = True
                                        break
                            else:
                                wait_until = monotonic() + poll_interval_seconds
                                while in_flight and not should_stop():
                                    remaining = wait_until - monotonic()
                                    if remaining <= 0:
                                        break
                                    done, _ = wait(
                                        in_flight,
                                        timeout=min(remaining, _STOP_CHECK_INTERVAL_SECONDS),
                                        return_when=FIRST_COMPLETED,
                                    )
                                    if done:
                                        if consume_completed(done):
                                            failed = True
                                        break
                        else:
                            _wait_until_next_poll(poll_interval_seconds, should_stop, stop_event)
                finally:
                    while in_flight:
                        done, _ = wait(in_flight, return_when=FIRST_COMPLETED)
                        if consume_completed(done):
                            failed = True

            if failed:
                return 1
            log_event("worker_stopped", worker=worker)
            return 0
    except Exception as error:
        log_event("worker_failed", worker=worker, error_type=type(error).__name__)
        return 1
    finally:
        worker_run_id.reset(run_context)
