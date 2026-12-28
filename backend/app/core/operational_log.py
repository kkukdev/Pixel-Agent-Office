"""민감 정보 비노출 원칙을 따르는 JSON 구조화 운영 로그 모듈"""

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
_active_external_trace: ContextVar[bool] = ContextVar("active_external_trace", default=False)


def is_external_request_traced() -> bool:
    """현재 실행 컨텍스트가 외부 요청 추적 블록 내부인지 여부 반환"""
    return _active_external_trace.get()


def _configure_stream_logging() -> None:
    """표준 출력에 한 줄당 하나의 JSON 이벤트를 출력하도록 운영 로거 초기화"""
    logger.handlers[:] = [logging.StreamHandler(sys.stdout)]
    logger.setLevel(logging.INFO)
    logger.disabled = False
    logger.propagate = False


def configure_worker_logging() -> None:
    """워커 표준 출력에 한 줄당 하나의 JSON 이벤트를 출력하도록 로거 초기화"""
    _configure_stream_logging()


def configure_api_logging() -> None:
    """FastAPI 서버 기동 시 표준 출력에 JSON 운영 이벤트를 출력하도록 로거 초기화"""
    _configure_stream_logging()


def log_event(
    event: str,
    *,
    worker: str | None = None,
    task_id: str | None = None,
    role_id: str | None = None,
    provider: str | None = None,
    model_id: str | None = None,
    project_id: str | None = None,
    pull_number: int | None = None,
    delivery_id: str | None = None,
    schedule_id: str | None = None,
    attempt: int | None = None,
    runtime_run_id: str | None = None,
    quota_reset_at: int | None = None,
    retry_at: int | None = None,
    status: str | None = None,
    error_code: str | None = None,
    publication_error: str | None = None,
    service: str | None = None,
    operation: str | None = None,
    error_type: str | None = None,
    http_status: int | None = None,
    elapsed_ms: int | None = None,
) -> None:
    """식별자·상태·오류 코드만 포함한 구조화 JSON 이벤트 기록

    요청 본문·헤더·자격 증명·예외 원문은 매개변수로 받지 않음

    Args:
        event: 기록할 이벤트 이름
        worker: 워커 식별자
        task_id: 관련 작업 ID
        role_id: 관련 에이전트 역할 ID
        provider: LLM 공급자 식별자
        model_id: LLM 모델 식별자
        project_id: 허용 프로젝트 식별자
        pull_number: 대상 GitHub PR 번호
        delivery_id: GitHub 웹훅 전달 UUID
        schedule_id: 정기 리서치 예약 ID
        attempt: 실행 또는 재시도 회차 번호
        runtime_run_id: 논리 런타임 실행 UUID
        quota_reset_at: 공급자가 알려 준 구독 갱신 시각(Unix 초)
        retry_at: 예약 작업의 재시도 시각(Unix 초)
        status: 작업 또는 처리 상태
        error_code: 내부 오류 코드
        publication_error: PR 리뷰 게시 오류 코드
        service: 외부 연동 서비스 이름
        operation: 외부 연동 세부 작업명
        error_type: 예외 클래스명
        http_status: 외부 응답 HTTP 상태 코드
        elapsed_ms: 소요 시간(밀리초)
    """
    if not logger.isEnabledFor(logging.INFO):
        return

    fields = {
        "worker": worker,
        "run_id": worker_run_id.get(),
        "task_id": task_id,
        "role_id": role_id,
        "provider": provider,
        "model_id": model_id,
        "project_id": project_id,
        "pull_number": pull_number,
        "delivery_id": delivery_id,
        "schedule_id": schedule_id,
        "attempt": attempt,
        "runtime_run_id": runtime_run_id,
        "quota_reset_at": quota_reset_at,
        "retry_at": retry_at,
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
def trace_external_request(
    task_id: str,
    service: str,
    operation: str,
    *,
    provider: str | None = None,
    model_id: str | None = None,
) -> Generator[None]:
    """작업에 연결된 외부 API 호출의 시작·완료·실패와 경과 시간 추적

    Args:
        task_id: 외부 호출을 수행하는 작업 ID
        service: 호출 대상 외부 서비스명
        operation: 수행하는 세부 작업 이름
        provider: LLM 공급자 식별자(선택)
        model_id: LLM 모델 식별자(선택)

    Yields:
        외부 호출 실행 컨텍스트

    Raises:
        Exception: 내부 블록에서 발생한 원본 예외를 로깅 후 그대로 재발생
    """
    started_at = monotonic()
    token = _active_external_trace.set(True)
    log_event(
        "external_request_started",
        task_id=task_id,
        service=service,
        operation=operation,
        provider=provider,
        model_id=model_id,
    )
    try:
        yield
    except Exception as error:
        status = error.response.status_code if isinstance(error, httpx2.HTTPStatusError) else None
        raw_code = getattr(error, "code", None)
        error_code = raw_code if isinstance(raw_code, str) else None
        log_event(
            "external_request_failed",
            task_id=task_id,
            service=service,
            operation=operation,
            provider=provider,
            model_id=model_id,
            error_code=error_code,
            error_type=type(error).__name__,
            http_status=status,
            elapsed_ms=round((monotonic() - started_at) * 1000),
        )
        raise
    else:
        log_event(
            "external_request_completed",
            task_id=task_id,
            service=service,
            operation=operation,
            provider=provider,
            model_id=model_id,
            elapsed_ms=round((monotonic() - started_at) * 1000),
        )
    finally:
        _active_external_trace.reset(token)
