"""오피스 사용자의 런타임 상태·선택지 조회와 구독 CLI 프로필 갱신"""

from time import time
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from pydantic import BaseModel, Field

from app.core import database as app_database
from app.infrastructure.llm.llm import LLMProviderError
from app.infrastructure.llm.llm_providers import provider_has_key
from app.modules.agents.agent_settings import AgentSettingsError, load_agent_settings
from app.modules.auth.github_auth import GitHubSession, require_github_session
from app.modules.projects.projects_router import get_reviewable_repositories
from app.modules.providers.provider_settings import resolve_role_models
from app.modules.runtimes.contracts import (
    AntigravityModelCatalog, AntigravityOptions, CodexModelCatalog, CodexOptions, ProfileId, RuntimeCapability,
    RuntimeContract, RuntimeErrorCode, RuntimeKind, RuntimeProfile,
)
from app.modules.runtimes.runner_transport import RunnerRequestError
from app.modules.runtimes.runner_settings_router import runner_settings_router
from app.modules.runtimes.runtime_profiles import (
    DEFAULT_API_PROFILE, LEGACY_RUNNER_ID, RuntimeProfileConflict, RuntimeProfileError, RuntimeProfileSettings,
    SubscriptionProfileNotFound, active_runner_id, load_runtime_profiles, require_subscription_profile, save_subscription_options,
)
from app.modules.runtimes.runtime_repository import last_subscription_limit
from app.modules.runtimes.subscription_client import configured_subscription_runner, probe_subscription_account


runtime_router = APIRouter(prefix="/api/runtime")
runtime_router.include_router(runner_settings_router)


class ProfileSubscriptionStatus(BaseModel):
    """계정·플랜·비용·포함량을 독립적으로 표시하기 위한 공개 확인 결과"""

    connection: Literal["unregistered", "connected", "connection_error"]
    account: Literal["authenticated", "login_required", "pending", "expired", "unknown"] = "unknown"
    paid_plan_verified: bool = False
    credits_blocked: bool = False
    quota: Literal["available", "exhausted", "unknown"] = "unknown"


class RuntimeProfileStatus(BaseModel):
    """설정과 명령이 공용으로 표시할 공개 프로필 및 준비 상태"""

    profile_id: str
    runtime: RuntimeKind
    capability: RuntimeCapability
    ready: bool | None = None  # 역할 미지정 API 프로필은 공급자 키 화면에서 확인
    error_code: RuntimeErrorCode | None = None
    quota_reset_at: int | None = None
    antigravity: AntigravityOptions | None = None
    codex: CodexOptions | None = Field(default=None, exclude_if=lambda value: value is None)
    subscription: ProfileSubscriptionStatus | None = Field(default=None, exclude_if=lambda value: value is None)


class AntigravityProfileUpdate(RuntimeContract):
    """선택한 모델과 편집을 시작할 때 조회한 설정"""

    selection: AntigravityOptions
    expected: AntigravityOptions | None


class CodexProfileUpdate(RuntimeContract):
    """현재 계정에서 선택한 Codex 옵션과 편집을 시작할 때 조회한 설정"""

    selection: CodexOptions
    expected: CodexOptions | None


class RuntimeProjectOptions(BaseModel):
    """접근 가능한 프로젝트의 프로필 허용 목록 및 기능별 자동 선택 규칙"""

    project_id: str
    allowed_profiles: list[str]
    automatic: dict[RuntimeCapability, str]


class RuntimeCatalog(BaseModel):
    """인증 데이터와 작업 공간 정보를 제외한 프로필 조회 응답"""

    profiles: list[RuntimeProfileStatus]
    projects: list[RuntimeProjectOptions] = Field(default_factory=list)


def _api_readiness(role_id: str | None) -> tuple[bool | None, RuntimeErrorCode | None]:
    """역할을 지정한 API 프로필에서만 기존 공급자 키 확인"""
    if role_id is None:
        return None, None
    try:
        models = resolve_role_models(role_id)
        if provider_has_key(models.primary.provider):
            return True, None
    except (ValueError, LLMProviderError):
        return False, "configuration"
    return False, "authentication"


def _subscription_status(
    profile: RuntimeProfile, settings: RuntimeProfileSettings | None,
) -> tuple[ProfileSubscriptionStatus, RuntimeErrorCode | None, int | None]:
    """실행 전과 같은 검증 결과를 화면의 독립적인 조건과 차단 사유로 변환"""
    with app_database.engine.connect() as connection:
        last_limit = last_subscription_limit(connection, profile.runtime)
    shared_reset_at = last_limit.reset_at if last_limit is not None and last_limit.waiting_for_reset(time()) else None
    quota: Literal["available", "exhausted", "unknown"] = "exhausted" if shared_reset_at is not None else "unknown"
    try:
        runner = configured_subscription_runner(profile.runtime, settings=settings)
        if runner is None:
            return ProfileSubscriptionStatus(connection="unregistered", quota=quota), "configuration", shared_reset_at
        probe = probe_subscription_account(runner, profile)
    except RunnerRequestError as error:
        return ProfileSubscriptionStatus(connection="connection_error", quota=quota), error.code, shared_reset_at or error.quota_reset_at
    except ValueError:
        return ProfileSubscriptionStatus(connection="connection_error", quota=quota), "configuration", shared_reset_at

    readiness = probe.readiness
    paid_plan = probe.expected_login and readiness.paid_subscription
    if paid_plan and readiness.included_quota_available is True:
        # 상태 조회 중 다른 워커가 소진을 기록했을 수 있으므로 양수 응답을 최신 이력과 대조
        with app_database.engine.connect() as connection:
            last_limit = last_subscription_limit(connection, profile.runtime)
    error = probe.blocking_error(last_limit)
    account = readiness.account_state or ("authenticated" if probe.expected_login else "unknown")
    quota = "unknown"
    reset_at = None
    if last_limit is not None and last_limit.waiting_for_reset(time()):
        quota = "exhausted"
        reset_at = max(last_limit.reset_at or 0, (readiness.quota_reset_at if paid_plan else None) or 0)
    elif paid_plan and (readiness.included_quota_available is False or readiness.error_code == "subscription_limit"):
        quota = "exhausted"
        reset_at = readiness.quota_reset_at
    elif paid_plan and readiness.included_quota_available is True and last_limit is not None and probe.has_unresolved_limit(last_limit):
        quota = "exhausted"
        reset_at = last_limit.reset_at
    elif paid_plan and readiness.included_quota_available is True and probe.quota_is_fresh:
        quota = "available"
    return ProfileSubscriptionStatus(
        connection="connected", account=account, quota=quota,
        paid_plan_verified=paid_plan,
        credits_blocked=probe.expected_login and readiness.credits_blocked,
    ), error.code if error else None, reset_at


def _profile_status(
    profile: RuntimeProfile, role_id: str | None = None, *, settings: RuntimeProfileSettings | None = None,
) -> RuntimeProfileStatus:
    """준비 상태와 현재 저장된 옵션을 공개 설정 형식으로 변환"""
    subscription = None
    quota_reset_at = None
    if profile.runtime == "api":
        ready, error_code = _api_readiness(role_id)
    elif profile.runtime in ("codex_cli", "antigravity_cli"):
        subscription, error_code, quota_reset_at = _subscription_status(profile, settings)
        ready = error_code is None
    else:
        ready, error_code = False, "configuration"
    definition = settings.profiles.get(profile.profile_id) if settings and profile.runtime == "codex_cli" else None
    return RuntimeProfileStatus(
        profile_id=profile.profile_id, runtime=profile.runtime, capability=profile.capability,
        ready=ready, error_code=error_code, quota_reset_at=quota_reset_at, antigravity=profile.antigravity,
        codex=definition.codex if definition else None, subscription=subscription,
    )


def _antigravity_catalog(settings: RuntimeProfileSettings | None = None) -> AntigravityModelCatalog:
    """등록된 루프백 실행기를 통해 현재 계정이 사용할 수 있는 읽기 모델만 조회"""
    try:
        runner = configured_subscription_runner("antigravity_cli", settings=settings)
        if runner is not None:
            return runner.antigravity_models()
    except RunnerRequestError as error:
        details = {
            "authentication": "실행기의 유료 Google 계정 로그인을 확인해 주세요.",
            "credits_not_blocked": "실행기의 추가 크레딧 차단 설정을 확인해 주세요.",
        }
        raise HTTPException(status_code=503, detail=details.get(error.code, "실행기의 Antigravity 모델 목록을 확인할 수 없습니다.")) from None
    except ValueError:
        pass
    raise HTTPException(status_code=503, detail="Antigravity 실행기 연결을 확인해 주세요.")


def _codex_catalog(settings: RuntimeProfileSettings) -> CodexModelCatalog:
    """명시적으로 등록한 Codex 실행기의 현재 ChatGPT 계정 목록 조회"""
    runner_id = active_runner_id(settings, "codex_cli")
    if runner_id in (None, LEGACY_RUNNER_ID):
        raise HTTPException(status_code=503, detail="구독 실행기에서 Codex 실행기를 등록해 주세요.")
    try:
        runner = configured_subscription_runner("codex_cli", settings=settings)
        if runner is not None:
            return runner.codex_models()
    except RunnerRequestError as error:
        if error.code == "authentication":
            raise HTTPException(status_code=503, detail="Codex 실행기에서 ChatGPT 로그인을 완료해 주세요.") from None
    except ValueError:
        pass
    raise HTTPException(status_code=503, detail="실행기의 Codex 모델 목록을 확인할 수 없습니다.")


@runtime_router.get("/codex/models", dependencies=[Depends(require_github_session)],
                    summary="Codex 모델 ID와 추론 강도 선택지 조회")
def read_codex_models(response: Response) -> CodexModelCatalog:
    """관리 세션에 로그인 계정의 현재 목록을 캐시 없이 제공"""
    try:
        settings = load_runtime_profiles()
    except RuntimeProfileError as error:
        raise HTTPException(status_code=503, detail=str(error)) from None
    response.headers["Cache-Control"] = "no-store"
    return _codex_catalog(settings)


@runtime_router.put("/profiles/{profile_id}/codex", dependencies=[Depends(require_github_session)],
                    summary="Codex 프로필의 모델 ID와 추론 강도 저장")
def update_codex_profile(
    profile_id: ProfileId, update: CodexProfileUpdate,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> RuntimeProfileStatus:
    """현재 계정 목록을 다시 검증한 설정만 저장하고 실제 실행 입력에서 제외"""
    if action != "runtime-codex-update":
        raise HTTPException(status_code=403, detail="런타임 설정 변경 요청을 확인할 수 없습니다.")
    try:
        settings = load_runtime_profiles()
        require_subscription_profile(settings, profile_id, "codex_cli")
        catalog = _codex_catalog(settings)
        selection = update.selection
        model = next((item for item in catalog.models if item.model_id == selection.model_id), None)
        if model is None or (selection.effort is not None and selection.effort not in model.efforts):
            raise HTTPException(status_code=422, detail="현재 Codex 계정이 지원하는 모델과 추론 강도를 선택해 주세요.")
        save_subscription_options(
            profile_id, "codex_cli", selection, expected=update.expected, checked_settings=settings,
        )
    except SubscriptionProfileNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from None
    except RuntimeProfileConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from None
    except RuntimeProfileError as error:
        raise HTTPException(status_code=503, detail=str(error)) from None
    return _profile_status(RuntimeProfile(profile_id=profile_id, runtime="codex_cli"), settings=settings).model_copy(
        update={"codex": selection},
    )


@runtime_router.get("/antigravity/models", dependencies=[Depends(require_github_session)],
                    summary="Antigravity 모델과 추론 강도 선택지 조회")
def read_antigravity_models() -> AntigravityModelCatalog:
    """관리 세션에 등록된 실행기의 모델 카탈로그 반환"""
    return _antigravity_catalog()


@runtime_router.put("/profiles/{profile_id}/antigravity", dependencies=[Depends(require_github_session)],
                    summary="Antigravity 프로필의 모델과 추론 강도 저장")
def update_antigravity_profile(
    profile_id: ProfileId, update: AntigravityProfileUpdate,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> RuntimeProfileStatus:
    """현재 계정 목록 검증 후 기존 Antigravity 프로필만 저장하고 실행 준비 상태 반환"""
    if action != "runtime-antigravity-update":
        raise HTTPException(status_code=403, detail="런타임 설정 변경 요청을 확인할 수 없습니다.")
    try:
        settings = load_runtime_profiles()
        require_subscription_profile(settings, profile_id, "antigravity_cli")
        catalog = _antigravity_catalog(settings)
        selection = update.selection
        model = next((item for item in catalog.models if item.model_id == selection.model_id), None)
        if model is None or (selection.effort is not None and selection.effort not in model.efforts):
            raise HTTPException(status_code=422, detail="현재 실행기가 지원하는 모델과 추론 강도를 선택해 주세요.")
        save_subscription_options(
            profile_id, "antigravity_cli", selection, expected=update.expected, checked_settings=settings,
        )
    except SubscriptionProfileNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from None
    except RuntimeProfileConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from None
    except RuntimeProfileError as error:
        raise HTTPException(status_code=503, detail=str(error)) from None
    return _profile_status(RuntimeProfile(profile_id=profile_id, runtime="antigravity_cli", antigravity=selection))


@runtime_router.get("/profiles", summary="런타임 프로필과 준비 상태 조회")
def read_runtime_catalog(
    response: Response,
    session: Annotated[GitHubSession, Depends(require_github_session)],
    role_id: Annotated[str | None, Query(pattern=r"^[a-z0-9][a-z0-9-]*$", max_length=64)] = None,
) -> RuntimeCatalog:
    """설정은 연결 상태만, 역할을 지정한 명령 화면은 접근 가능한 프로젝트 규칙까지 반환"""
    try:
        settings = load_runtime_profiles()
        if role_id is not None and not any(role.role_id == role_id for role in load_agent_settings().roles):
            raise HTTPException(status_code=422, detail="설정된 역할을 지정해 주세요.")
    except (RuntimeProfileError, AgentSettingsError):
        raise HTTPException(status_code=503, detail="런타임 프로필 설정을 확인해 주세요.") from None

    profiles = {DEFAULT_API_PROFILE: RuntimeProfile(profile_id=DEFAULT_API_PROFILE, runtime="api")}
    profiles.update({
        profile_id: RuntimeProfile(profile_id=profile_id, runtime=definition.runtime, antigravity=definition.antigravity)
        for profile_id, definition in settings.profiles.items()
    })
    projects = []
    if role_id is not None and settings.projects:
        repositories = get_reviewable_repositories(session)
        for project_id, rules in settings.projects.items():
            if project_id not in repositories:
                continue
            allowed = [
                profile_id for profile_id in dict.fromkeys(rules.allowed_profiles)
                if profile_id in profiles and (profiles[profile_id].capability == "text" or rules.workspace is not None)
            ]
            automatic = {
                capability: profile_id for capability, profile_id in rules.automatic.items()
                if profile_id in allowed and profiles[profile_id].capability == capability
            }
            if allowed:
                projects.append(RuntimeProjectOptions(project_id=project_id, allowed_profiles=allowed, automatic=automatic))
        selectable = {DEFAULT_API_PROFILE, *(name for project in projects for name in project.allowed_profiles)}
        profiles = {name: profile for name, profile in profiles.items() if name in selectable}
    elif role_id is not None:
        profiles = {DEFAULT_API_PROFILE: profiles[DEFAULT_API_PROFILE]}

    response.headers["Cache-Control"] = "no-store"
    return RuntimeCatalog(
        profiles=[_profile_status(profile, role_id, settings=settings) for profile in profiles.values()], projects=projects,
    )
