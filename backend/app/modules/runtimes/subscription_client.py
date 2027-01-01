"""내부 CLI 실행기의 모델 조회·구독 확인·단건 제어용 루프백 클라이언트"""

from dataclasses import dataclass
from os import getenv
from time import time
from typing import Literal, Protocol

from pydantic import ValidationError

from app.modules.runtimes.contracts import (
    AntigravityModelCatalog, CodexModelCatalog, RuntimeAttempt, RuntimeContract, RuntimeErrorCode, RuntimeProfile, RuntimeRequest, RuntimeResult,
    RunnerAttemptStatus, SubscriptionKind, SubscriptionLimitObservation, SubscriptionReadiness,
)
from app.modules.runtimes.runner_transport import LoopbackRunner, RunnerRequestError
from app.modules.runtimes.runtime_profiles import (
    COMPOSE_RUNNER_ENDPOINTS, LEGACY_RUNNER_ID, RuntimeProfileSettings, active_runner_id, load_runtime_profiles,
)


SUBSCRIPTION_TIMEOUT_SECONDS = 120
SUBSCRIPTION_ADMIN_TIMEOUT_SECONDS = 5
# Antigravity는 여러 독립 CLI 조회로 계정·모델별 한도를 확인
ANTIGRAVITY_READINESS_TIMEOUT_SECONDS = 18


class _AntigravityModelsResponse(AntigravityModelCatalog):
    """내부 목록과 함께 전달되는 정규화된 조회 실패 사유"""

    error_code: RuntimeErrorCode | None = None


class _CodexModelsResponse(CodexModelCatalog):
    """공식 Codex 목록에 전달되는 실행기 정규화 오류"""

    error_code: RuntimeErrorCode | None = None


RunnerAccountStatus = Literal["authenticated", "login_required", "unknown"]


class _RunnerStatus(RuntimeContract):
    """공급자 식별과 상태 조회에 필요한 최소 내부 응답"""

    runtime: SubscriptionKind
    account_status: RunnerAccountStatus


class SubscriptionRunner(Protocol):
    """선택된 CLI에 실행 전 확인과 단건 제어를 요청하는 워커 경계"""

    def readiness(self, profile: RuntimeProfile) -> SubscriptionReadiness:
        """대상 프로필의 개인 구독 및 포함량 상태 확인"""
        ...

    def execute(self, request: RuntimeRequest) -> RuntimeResult:
        """승인된 작업 공간을 사용하는 하나의 실행 시도 전달"""
        ...

    def cancel(self, attempt: RuntimeAttempt) -> None:
        """한도 소진이나 통신 실패 뒤 동일 시도만 종료 요청"""
        ...

    def attempt_status(self, attempt: RuntimeAttempt, runtime: SubscriptionKind, *, timeout: float) -> RunnerAttemptStatus:
        """인증된 연결에서 같은 구독 실행의 상태 확인"""
        ...


class SubscriptionRunnerClient(LoopbackRunner):
    """설치 운영자가 연결한 내부 구독 런타임에만 CLI 요청 전달"""

    _allowed_endpoints = frozenset(COMPOSE_RUNNER_ENDPOINTS.values())

    def account_status(self, runtime: SubscriptionKind, *, check_account: bool = True) -> RunnerAccountStatus:
        """인증된 루프백 실행기의 공급자와 간단한 로그인 상태 확인"""
        payload = {} if check_account else {"check_account": False}
        response = self.post("/internal/runtime/status", payload, timeout=SUBSCRIPTION_ADMIN_TIMEOUT_SECONDS)
        try:
            status = _RunnerStatus.model_validate(response)
        except ValidationError:
            raise RunnerRequestError("invalid_response") from None
        if status.runtime != runtime:
            raise RunnerRequestError("configuration")
        return status.account_status

    def attempt_status(self, attempt: RuntimeAttempt, runtime: SubscriptionKind, *, timeout: float) -> RunnerAttemptStatus:
        """계정 또는 모델 호출 없이 지정된 시도만 조회"""
        return self.read_attempt_status("/internal/runtime/status", attempt, runtime, timeout=timeout)

    def readiness(self, profile: RuntimeProfile) -> SubscriptionReadiness:
        """공급자 로그인·구독·추가 결제 차단에 대한 구조화된 조회 응답 검증"""
        timeout = ANTIGRAVITY_READINESS_TIMEOUT_SECONDS if profile.runtime == "antigravity_cli" else SUBSCRIPTION_ADMIN_TIMEOUT_SECONDS
        response = self.post(
            "/internal/runtime/readiness", profile.model_dump(exclude_none=True), timeout=timeout,
        )
        try:
            return SubscriptionReadiness.model_validate(response)
        except ValidationError:
            raise RunnerRequestError("invalid_response") from None

    def antigravity_models(self) -> AntigravityModelCatalog:
        """승인된 내부 실행기에서 현재 계정의 모델·강도만 조회"""
        response = self.post("/internal/runtime/models", {}, timeout=ANTIGRAVITY_READINESS_TIMEOUT_SECONDS)
        try:
            result = _AntigravityModelsResponse.model_validate(response)
        except ValidationError:
            raise RunnerRequestError("invalid_response") from None
        if result.error_code is not None:
            raise RunnerRequestError(result.error_code)
        return AntigravityModelCatalog(models=result.models)

    def codex_models(self) -> CodexModelCatalog:
        """등록된 Codex 실행기의 목록과 강도를 공통 내부 HTTP 채널로 조회"""
        response = self.post("/internal/runtime/models", {}, timeout=SUBSCRIPTION_ADMIN_TIMEOUT_SECONDS)
        try:
            result = _CodexModelsResponse.model_validate(response)
        except ValidationError:
            raise RunnerRequestError("invalid_response") from None
        if result.error_code is not None:
            raise RunnerRequestError(result.error_code)
        return CodexModelCatalog(models=result.models)

    def execute(self, request: RuntimeRequest) -> RuntimeResult:
        """마감 시각 내 승인된 실행 시도 한 건의 정규화 결과 반환"""
        remaining = request.deadline - time()
        if remaining <= 0:
            raise RunnerRequestError("timeout")
        response = self.post("/internal/runtime/execute", request.model_dump(exclude_none=True), timeout=remaining)
        try:
            return RuntimeResult.model_validate(response)
        except ValidationError:
            raise RunnerRequestError("invalid_response") from None

    def cancel(self, attempt: RuntimeAttempt) -> None:
        """선택했던 시도의 종료를 요청하고 확인되지 않은 응답 거절"""
        response = self.post("/internal/runtime/cancel", attempt.model_dump(), timeout=SUBSCRIPTION_ADMIN_TIMEOUT_SECONDS)
        if response != {"stopped": True}:
            raise RunnerRequestError("invalid_response")


def runner_link(settings: RuntimeProfileSettings, runtime: SubscriptionKind, runner_id: str) -> SubscriptionRunnerClient:
    """운영자가 허용한 주소와 프로세스 환경의 토큰으로 내부 연결 구성"""
    if runner_id != LEGACY_RUNNER_ID:
        definition = settings.runners.get(runner_id)
        if definition is None or definition.runtime != runtime:
            raise RunnerRequestError("configuration")
        token = getenv(f"AGENT_SERVER_RUNNER_{runner_id.upper().replace('-', '_')}_TOKEN")
        return SubscriptionRunnerClient(port=definition.port, token=token or "", host=definition.host)

    port = getenv("AGENT_SERVER_RUNTIME_PORT")
    token = getenv("AGENT_SERVER_RUNTIME_TOKEN")
    if not port or not port.isascii() or not port.isdecimal() or len(port) > 5 or not token:
        raise ValueError("AGENT_SERVER_RUNTIME_PORT와 AGENT_SERVER_RUNTIME_TOKEN을 확인해 주세요.")
    return SubscriptionRunnerClient(port=int(port), token=token)


def configured_subscription_runner(
    runtime: SubscriptionKind, *, settings: RuntimeProfileSettings | None = None,
) -> SubscriptionRunnerClient | None:
    """현재 공급자에 등록된 실행기만 확인하고 기존 단일 실행기와 호환"""
    settings = settings if settings is not None else load_runtime_profiles()
    runner_id = active_runner_id(settings, runtime)
    if runner_id is None:
        return None
    runner = runner_link(settings, runtime, runner_id)
    if runner_id != LEGACY_RUNNER_ID:
        # 연결된 포트가 다른 공급자의 프로세스로 바뀌어도 요청 전송 방지
        runner.account_status(runtime, check_account=False)
    return runner


@dataclass(frozen=True)
class SubscriptionProbe:
    """UI와 워커가 공용으로 사용하는 계정·비용·포함량 확인 결과"""

    readiness: SubscriptionReadiness
    expected_login: bool
    quota_is_fresh: bool

    def has_unresolved_limit(self, last_limit: SubscriptionLimitObservation | None) -> bool:
        """공유 한도 갱신 대기 또는 마지막 소진 이후 확인되지 않은 잔여량 판단"""
        if last_limit is None:
            return False
        if last_limit.waiting_for_reset(time()):
            return True
        checked_at = self.readiness.checked_at or 0
        return checked_at <= last_limit.observed_at or checked_at < (last_limit.reset_at or 0)

    def blocking_error(self, last_limit: SubscriptionLimitObservation | None) -> RunnerRequestError | None:
        """신선한 기본 포함량과 모든 구독 실행 조건이 확인된 경우만 실행 허용"""
        readiness = self.readiness
        if readiness.error_code in ("configuration", "credits_not_blocked", "connection", "timeout", "invalid_response"):
            return RunnerRequestError(readiness.error_code)
        if not self.expected_login or not readiness.paid_subscription:
            return RunnerRequestError("authentication")
        if not readiness.credits_blocked:
            return RunnerRequestError("credits_not_blocked")
        if readiness.included_quota_available is False or readiness.error_code == "subscription_limit":
            reset_at = readiness.quota_reset_at
            if last_limit is not None and last_limit.waiting_for_reset(time()):
                reset_at = max(reset_at or 0, last_limit.reset_at or 0)
            return RunnerRequestError("subscription_limit", quota_reset_at=reset_at)
        if not readiness.ready or readiness.error_code is not None:
            return RunnerRequestError(readiness.error_code or "configuration")
        if readiness.included_quota_available is True and last_limit is not None and self.has_unresolved_limit(last_limit):
            return RunnerRequestError("subscription_limit", quota_reset_at=last_limit.reset_at)
        if readiness.included_quota_available is not True or not self.quota_is_fresh:
            return RunnerRequestError("configuration")
        return None


def probe_subscription_account(runner: SubscriptionRunner, profile: RuntimeProfile) -> SubscriptionProbe:
    """실행기 조회 시각·인증 방식·공급자별 준비 증거를 함께 보관"""
    started_at = int(time())
    readiness = runner.readiness(profile)
    required_auth = "chatgpt" if profile.runtime == "codex_cli" else "google"
    expected_login = readiness.auth_mode == required_auth and readiness.account_state in (None, "authenticated")
    return SubscriptionProbe(readiness, expected_login, started_at <= (readiness.checked_at or 0) <= int(time()))
