"""워커 공통 직렬·병렬 폴링 루프 및 그레이스풀 셧다운 제어 모듈"""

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

from app.core.operational_log import log_event, worker_run_id
from app.workers.task_leases import TaskLeaseLostError


POLL_INTERVAL_SECONDS = 2
DEFAULT_MAX_WORKERS = 15
_STOP_CHECK_INTERVAL_SECONDS = 0.2

ClaimedTaskT = TypeVar("ClaimedTaskT")


@contextmanager
def _install_stop_handlers(on_stop: Callable[[int, FrameType | None], None]) -> Generator[None]:
    """메인 스레드 실행 시에만 SIGINT·SIGTERM 종료 핸들러 등록 및 종료 시 복원"""
    # 서브 스레드에서는 signal 등록이 ValueError를 유발하므로 건너뜀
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
    """종료 요청을 짧은 주기로 확인하며 다음 폴링 시각까지 분할 대기"""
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
    """단일 스레드 순차 폴링 루프 실행 및 종료 요청 시 현재 작업 완료 후 종료

    Args:
        worker: 운영 로그에 기록할 워커 이름
        run_next: 대기 작업 1건을 점유·실행하는 콜백

    Returns:
        정상 종료 시 0, 치명적 예외 발생 시 1
    """
    stop_requested = False

    def request_stop(_signum: int, _frame: FrameType | None) -> None:
        """종료 시그널 수신 시 신규 폴링 중단 플래그 설정"""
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
    """점유와 실행을 분리한 스레드 풀 병렬 폴링 루프 및 그레이스풀 셧다운 실행

    Args:
        worker: 운영 로그에 기록할 워커 이름
        claim_next: 다음 대기 작업 1건을 원자적으로 점유하는 콜백
        execute_claimed: 점유한 작업을 작업자 스레드에서 실행하는 콜백
        max_workers: 스레드 풀 최대 동시 실행 워커 수
        poll_interval_seconds: 점유 가능한 작업이 없을 때 재폴링 대기 간격(초)
        stop_event: 외부에서 루프 중단을 알리는 선택적 스레딩 이벤트

    Returns:
        정상 종료 시 0, 복구 불가능한 예외 발생 시 1

    Raises:
        ValueError: `max_workers` 또는 `poll_interval_seconds` 범위 위반 시 발생
    """
    if max_workers < 1:
        raise ValueError("max_workers는 1 이상이어야 합니다.")
    if poll_interval_seconds <= 0:
        raise ValueError("poll_interval_seconds는 0보다 커야 합니다.")

    stop_requested = False

    def request_stop(_signum: int, _frame: FrameType | None) -> None:
        """종료 시그널 수신 시 신규 점유 중단 플래그 설정"""
        nonlocal stop_requested
        stop_requested = True

    def should_stop() -> bool:
        """시그널 또는 외부 stop_event 기반 중단 여부 반환"""
        return stop_requested or (stop_event is not None and stop_event.is_set())

    run_context = worker_run_id.set(str(uuid4()))
    try:
        with _install_stop_handlers(request_stop):
            log_event("worker_started", worker=worker)
            in_flight: set[Future[tuple[str, str] | None]] = set()
            failed = False

            def consume_completed(completed: set[Future[tuple[str, str] | None]]) -> bool:
                """완료된 Future 결과 회수 및 치명적 예외 발생 여부 반환"""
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

                        # 여유 슬롯이 있는 동안 가능한 대기 작업을 연속 점유해 스레드 풀에 제출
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

                            # worker_run_id 컨텍스트 변수를 워커 스레드로 전파하기 위해 copy_context 사용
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
                                # 슬롯이 가득 찬 경우 최소 1건 완료 또는 종료 요청 시까지 대기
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
                                # 여유 슬롯은 있으나 대기 작업이 없을 때 완료 이벤트 또는 폴링 만료까지 대기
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
                    # 종료·실패 전환 시 신규 점유만 중단하고 이미 실행 중인 작업은 끝까지 회수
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
