"""루프백 Runner 응답 복구와 만료된 런타임 임대의 원자적 종료"""

from collections.abc import Callable
from time import monotonic, sleep, time

from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.core.operational_log import log_event
from app.modules.orchestration.plan_repository import advance_task_plan
from app.modules.permissions.permission_repository import expire_task_grants
from app.modules.runtimes.contracts import RunnerAttemptStatus, RuntimeAttempt, RuntimeCommandChoice, RuntimeResult, SubscriptionKind
from app.modules.runtimes.runner_transport import RunnerRequestError
from app.modules.runtimes.runtime_profiles import LEGACY_RUNNER_ID, load_runtime_profiles
from app.modules.runtimes.runtime_repository import ExpiredRuntimeAttempt, expire_runtime_attempt, read_expired_runtime_attempt
from app.modules.runtimes.subscription_client import runner_link
from app.modules.tasks.task_history import record_task_status_change
from app.workers.task_leases import TaskLeaseLostError


def recover_runner_response(
    attempt: RuntimeAttempt, deadline: int, read_status: Callable[[float], RunnerAttemptStatus],
) -> RuntimeResult | None:
    """응답 유실 후 남은 마감 시간 안에서 같은 시도의 캐시된 결과만 조회"""
    until = monotonic() + max(0, min(2.0, deadline - time()))
    while (remaining := until - monotonic()) > 0 and time() < deadline:
        try:
            status = read_status(remaining)
        except RunnerRequestError:
            return None
        if not isinstance(status, RunnerAttemptStatus) or status.attempt != attempt or time() >= deadline:
            return None
        if status.state != "running":
            result = status.result
            if result is not None and result.status == "completed" and (not (result.summary or "").strip() or result.error_code):
                return None
            return result
        sleep(min(0.1, max(0, until - monotonic())))
    return None


def _stop_expired_subscription(expired: ExpiredRuntimeAttempt, runtime: SubscriptionKind) -> None:
    """접수한 실행기의 동일 시도가 아직 실행 중이면 취소하고 정리 확인"""
    run = expired.run
    attempt = RuntimeAttempt(task_id=run.task_id, run_id=run.run_id, attempt_id=run.attempt_id)
    try:
        choice = RuntimeCommandChoice.model_validate_json(expired.choice_json) if expired.choice_json else None
        if choice is not None and "runner_id" in choice.model_fields_set and choice.runner_id is None:
            return
        # 연결이 바뀐 경우에도 새 Runner로 대체하지 않고 접수한 등록 ID만 사용
        client = runner_link(load_runtime_profiles(), runtime, (choice.runner_id if choice else None) or LEGACY_RUNNER_ID)
        status = client.attempt_status(attempt, runtime, timeout=2.0)
        if status.state == "running":
            client.cancel(attempt)
    except (OSError, ValueError, RunnerRequestError) as error:
        code = error.code if isinstance(error, RunnerRequestError) else "configuration"
        log_event("runtime_cancel_unconfirmed", worker="unified", task_id=run.task_id, error_code=code)


def recover_expired_runtime(engine: Engine, role_id: str) -> None:
    """워커 순회마다 역할별 만료 시도 한 건을 재전송 없이 종료"""
    with engine.connect() as connection:
        expired = read_expired_runtime_attempt(connection, role_id)
    if expired is None:
        return
    run = expired.run
    if run.status == "running" and run.runtime in ("codex_cli", "antigravity_cli"):
        _stop_expired_subscription(expired, run.runtime)

    with engine.begin() as connection:
        if not expire_runtime_attempt(connection, expired):
            return
        updated = connection.execute(text("""
            UPDATE tasks SET status = 'failed', error_code = 'timeout', result_markdown = NULL,
                lease_token = NULL, lease_expires_at = NULL, lease_model = NULL, lease_seat = NULL
            WHERE task_id = :task_id AND status = 'running'
                AND lease_token = :lease_token AND lease_expires_at <= unixepoch()
            RETURNING task_id
        """), {"task_id": run.task_id, "lease_token": expired.lease_token}).scalar_one_or_none()
        if updated is None:
            raise TaskLeaseLostError("만료된 런타임 시도와 작업 임대가 일치하지 않습니다.")
        expire_task_grants(connection, run.task_id)
        record_task_status_change(connection, run.task_id, "running", "failed")
        if expired.parent_task_id is not None:
            advance_task_plan(connection, expired.parent_task_id)
