"""내부 CLI 실행기의 모델 조회·구독 확인·단건 제어용 루프백 클라이언트"""

from os import getenv
from time import time
from typing import Protocol

from pydantic import ValidationError

from app.modules.runtimes.contracts import (
    AntigravityModelCatalog, RuntimeAttempt, RuntimeErrorCode, RuntimeProfile, RuntimeRequest, RuntimeResult,
    SubscriptionReadiness,
)
from app.modules.runtimes.runner_transport import LoopbackRunner, RunnerRequestError


SUBSCRIPTION_TIMEOUT_SECONDS = 120
SUBSCRIPTION_ADMIN_TIMEOUT_SECONDS = 5
# Antigravity는 여러 독립 CLI 조회로 계정·모델별 한도를 확인
ANTIGRAVITY_READINESS_TIMEOUT_SECONDS = 18


class _AntigravityModelsResponse(AntigravityModelCatalog):
    """내부 목록과 함께 전달되는 정규화된 조회 실패 사유"""

    error_code: RuntimeErrorCode | None = None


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


class SubscriptionRunnerClient(LoopbackRunner):
    """설치 운영자가 연결한 내부 구독 런타임에만 CLI 요청 전달"""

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


def configured_subscription_runner() -> SubscriptionRunnerClient | None:
    """내부 연결이 명시된 환경에서만 구독 실행 클라이언트 구성"""
    port = getenv("AGENT_SERVER_RUNTIME_PORT")
    token = getenv("AGENT_SERVER_RUNTIME_TOKEN")
    if port is None and token is None:
        return None
    if not port or not port.isascii() or not port.isdecimal() or len(port) > 5 or not token:
        raise ValueError("AGENT_SERVER_RUNTIME_PORT와 AGENT_SERVER_RUNTIME_TOKEN을 확인해 주세요.")
    return SubscriptionRunnerClient(port=int(port), token=token)


def check_subscription_account(runner: SubscriptionRunner, profile: RuntimeProfile) -> SubscriptionReadiness:
    """준비 상태 조회 결과가 승인된 유료 로그인, 비용 차단, 신선한 구독량인지 확인"""
    started_at = int(time())
    readiness = runner.readiness(profile)
    if readiness.error_code in ("configuration", "credits_not_blocked", "connection", "timeout", "invalid_response"):
        raise RunnerRequestError(readiness.error_code)
    required_auth = "chatgpt" if profile.runtime == "codex_cli" else "google"
    if readiness.auth_mode != required_auth or not readiness.paid_subscription:
        raise RunnerRequestError("authentication")
    if not readiness.credits_blocked:
        raise RunnerRequestError("credits_not_blocked")
    if readiness.included_quota_available is False or readiness.error_code == "subscription_limit":
        raise RunnerRequestError("subscription_limit", quota_reset_at=readiness.quota_reset_at)
    if not readiness.ready or readiness.error_code is not None:
        raise RunnerRequestError(readiness.error_code or "configuration")
    if readiness.included_quota_available is not True or not started_at <= (readiness.checked_at or 0) <= int(time()):
        raise RunnerRequestError("configuration")
    return readiness
