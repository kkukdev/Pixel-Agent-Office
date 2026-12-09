import logging
import sys
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from json import dumps
from time import monotonic

import httpx2


logger = logging.getLogger("pixel_agent_office.operations")
worker_run_id: ContextVar[str | None] = ContextVar("worker_run_id", default=None)


def configure_worker_logging() -> None:
    """콘솔의 한 줄을 JSON 이벤트 하나로 출력한다."""
    logger.handlers[:] = [logging.StreamHandler(sys.stdout)]
    logger.setLevel(logging.INFO)
    logger.disabled = False
    logger.propagate = False


def log_event(
    event: str,
    *,
    worker: str | None = None,
    task_id: str | None = None,
    status: str | None = None,
    error_code: str | None = None,
    publication_error: str | None = None,
    service: str | None = None,
    operation: str | None = None,
    error_type: str | None = None,
    http_status: int | None = None,
    elapsed_ms: int | None = None,
) -> None:
    """식별자와 상태만 기록하고 요청 본문·헤더·예외 문자열은 받지 않는다."""
    if not logger.isEnabledFor(logging.INFO):
        return

    fields = {
        "worker": worker,
        "run_id": worker_run_id.get(),
        "task_id": task_id,
        "status": status,
        "error_code": error_code,
        "publication_error": publication_error,
        "service": service,
        "operation": operation,
        "error_type": error_type,
        "http_status": http_status,
        "elapsed_ms": elapsed_ms,
    }
    logger.info("%s", dumps({
        "timestamp": datetime.now(UTC).isoformat(timespec="milliseconds"),
        "event": event,
        **{key: value for key, value in fields.items() if value is not None},
    }, ensure_ascii=False))


@contextmanager
def trace_external_request(task_id: str, service: str, operation: str) -> Generator[None]:
    """작업에 연결된 외부 호출의 결과와 경과 시간을 기록한다."""
    started_at = monotonic()
    log_event("external_request_started", task_id=task_id, service=service, operation=operation)
    try:
        yield
    except Exception as error:
        status = error.response.status_code if isinstance(error, httpx2.HTTPStatusError) else None
        log_event(
            "external_request_failed", task_id=task_id, service=service, operation=operation,
            error_type=type(error).__name__, http_status=status, elapsed_ms=round((monotonic() - started_at) * 1000),
        )
        raise
    else:
        log_event(
            "external_request_completed", task_id=task_id, service=service, operation=operation,
            elapsed_ms=round((monotonic() - started_at) * 1000),
        )
