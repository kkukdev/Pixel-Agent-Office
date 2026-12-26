"""로그인한 오피스 사용자의 런타임 준비 상태와 명령 선택지 조회"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.core import database as app_database
from app.infrastructure.llm.llm import LLMProviderError
from app.infrastructure.llm.llm_providers import provider_has_key
from app.modules.agents.agent_settings import AgentSettingsError, load_agent_settings
from app.modules.auth.github_auth import GitHubSession, require_github_session
from app.modules.projects.projects_router import get_reviewable_repositories
from app.modules.providers.provider_settings import resolve_role_models
from app.modules.runtimes.contracts import RuntimeCapability, RuntimeErrorCode, RuntimeKind, RuntimeProfile
from app.modules.runtimes.runner_transport import RunnerRequestError
from app.modules.runtimes.runtime_profiles import DEFAULT_API_PROFILE, RuntimeProfileError, load_runtime_profiles
from app.modules.runtimes.runtime_repository import last_subscription_limit
from app.modules.runtimes.subscription_client import check_subscription_account, configured_subscription_runner


runtime_router = APIRouter(prefix="/api/runtime")


class RuntimeProfileStatus(BaseModel):
    """설정과 명령이 공용으로 표시할 공개 프로필 및 준비 상태"""

    profile_id: str
    runtime: RuntimeKind
    capability: RuntimeCapability
    ready: bool | None = None  # 역할 미지정 API 프로필은 공급자 키 화면에서 확인
    error_code: RuntimeErrorCode | None = None
    quota_reset_at: int | None = None


class RuntimeProjectOptions(BaseModel):
    """접근 가능한 프로젝트의 프로필 허용 목록 및 기능별 자동 선택 규칙"""

    project_id: str
    allowed_profiles: list[str]
    automatic: dict[RuntimeCapability, str]


class RuntimeCatalog(BaseModel):
    """인증 데이터와 작업 공간 정보를 제외한 프로필 조회 응답"""

    profiles: list[RuntimeProfileStatus]
    projects: list[RuntimeProjectOptions] = Field(default_factory=list)


def _readiness(profile: RuntimeProfile, role_id: str | None) -> tuple[bool | None, RuntimeErrorCode | None, int | None]:
    """역할 API 키 또는 신뢰된 CLI 실행기의 유료 구독 정책 상태 확인"""
    try:
        if profile.runtime == "api":
            if role_id is None:
                return None, None, None
            models = resolve_role_models(role_id)
            if provider_has_key(models.primary.provider):
                return True, None, None
            return False, "authentication", None

        runner = configured_subscription_runner()
        if runner is None:
            return False, "configuration", None
        readiness = check_subscription_account(runner, profile)
        with app_database.engine.connect() as connection:
            blocked_at = last_subscription_limit(connection, profile.runtime)
        if blocked_at is not None and (readiness.checked_at or 0) <= blocked_at:
            return False, "subscription_limit", readiness.quota_reset_at
    except RunnerRequestError as error:
        return False, error.code, error.quota_reset_at
    except (ValueError, LLMProviderError):
        return False, "configuration", None
    return True, None, None


@runtime_router.get("/profiles", summary="런타임 프로필과 준비 상태 조회")
def read_runtime_catalog(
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

    statuses = []
    for profile in profiles.values():
        ready, error_code, quota_reset_at = _readiness(profile, role_id)
        statuses.append(RuntimeProfileStatus(
            profile_id=profile.profile_id, runtime=profile.runtime, capability=profile.capability,
            ready=ready, error_code=error_code, quota_reset_at=quota_reset_at,
        ))
    return RuntimeCatalog(profiles=statuses, projects=projects)
