"""기존 역할별 API 모델과 선택적 런타임 프로필 YAML의 호환 조회"""

from typing import Annotated, Literal

from pydantic import Field, ValidationError, model_validator
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from app.core.paths import PROJECT_ROOT
from app.modules.providers.provider_settings import RoleModels, resolve_role_models
from app.modules.runtimes.contracts import (
    AntigravityOptions, ProfileId, RuntimeCapability, RuntimeContract, RuntimeProfile, RuntimeSelection, RuntimeWorkspace,
)


RUNTIME_PROFILES_PATH = PROJECT_ROOT / "config" / "runtime-profiles.yaml"
DEFAULT_API_PROFILE = "existing-api"


class RuntimeProfileError(ValueError):
    """런타임 프로필 설정 조회 또는 검증 실패"""


class ApiRuntimeProfile(RuntimeProfile):
    """기존 공급자 설정과 동일한 역할별 주·예비 모델 참조"""

    runtime: Literal["api"] = "api"
    models: RoleModels


class RuntimeProfileDefinition(RuntimeContract):
    """YAML에서 허용하는 런타임 선언, 인증정보와 테스트 실행기 등록 제외"""

    runtime: Literal["api", "codex_cli", "antigravity_cli"]
    antigravity: AntigravityOptions | None = None

    @model_validator(mode="after")
    def check_runtime_options(self) -> "RuntimeProfileDefinition":
        """런타임과 모델 옵션이 일치하는 선언만 허용"""
        if self.antigravity is not None and self.runtime != "antigravity_cli":
            raise ValueError("Antigravity 모델은 Antigravity CLI 프로필에만 지정할 수 있습니다.")
        return self


class ProjectRuntimeRules(RuntimeContract):
    """허용 프로필, 기능별 첫 선택과 프로젝트에 고정된 읽기 전용 스냅샷"""

    allowed_profiles: Annotated[list[ProfileId], Field(min_length=1)]
    automatic: dict[RuntimeCapability, ProfileId] = Field(default_factory=dict)
    workspace: RuntimeWorkspace | None = None


class RuntimeProfileSettings(RuntimeContract):
    """프로필 ID를 명명된 런타임 정의에 연결하는 설정"""

    profiles: dict[ProfileId, RuntimeProfileDefinition] = Field(default_factory=dict)
    projects: dict[ProfileId, ProjectRuntimeRules] = Field(default_factory=dict)


def load_runtime_profiles() -> RuntimeProfileSettings:
    """독립 프로필 YAML을 읽고 미설정이면 빈 정의를 반환"""
    try:
        with RUNTIME_PROFILES_PATH.open(encoding="utf-8") as stream:
            settings = RuntimeProfileSettings.model_validate(YAML(typ="safe", pure=True).load(stream))
    except FileNotFoundError:
        return RuntimeProfileSettings()
    except (OSError, UnicodeError, YAMLError, ValidationError):
        raise RuntimeProfileError("config/runtime-profiles.yaml의 런타임 프로필을 확인해 주세요.") from None
    if DEFAULT_API_PROFILE in settings.profiles:
        raise RuntimeProfileError(f"{DEFAULT_API_PROFILE}은 기존 API 프로필의 예약 이름입니다.")
    return settings


def resolve_runtime_profile(
    role_id: str, *, profile_id: str = DEFAULT_API_PROFILE, model_override: str | None = None,
    settings: RuntimeProfileSettings | None = None,
) -> RuntimeProfile:
    """기본 API는 기존 YAML 해석을 재사용하고 지정된 프로필만 독립 설정에서 조회"""
    if profile_id == DEFAULT_API_PROFILE:
        return ApiRuntimeProfile(profile_id=profile_id, models=resolve_role_models(role_id, model_override))

    definitions = settings if settings is not None else load_runtime_profiles()
    definition = definitions.profiles.get(profile_id)
    if definition is None:
        raise RuntimeProfileError("지정한 런타임 프로필을 찾을 수 없습니다.")
    if definition.runtime == "api":
        return ApiRuntimeProfile(profile_id=profile_id, models=resolve_role_models(role_id, model_override))
    if model_override is not None:
        raise RuntimeProfileError("기존 API 모델 오버라이드는 CLI 프로필에 적용할 수 없습니다.")
    return RuntimeProfile(profile_id=profile_id, runtime=definition.runtime, antigravity=definition.antigravity)


def select_runtime_profile(
    role_id: str, *, project_id: str | None, capability: RuntimeCapability, selection: RuntimeSelection,
) -> tuple[RuntimeProfile, RuntimeWorkspace | None]:
    """명시적 지정이나 프로젝트 규칙을 적용하고 허용된 기능과 스냅샷만 전달"""
    if selection.mode == "legacy" or (project_id is None and selection.profile_id == DEFAULT_API_PROFILE):
        if capability != "text":
            raise RuntimeProfileError("기존 API 프로필은 텍스트 작업에만 사용할 수 있습니다.")
        return resolve_runtime_profile(role_id), None

    settings = load_runtime_profiles()
    rules = settings.projects.get(project_id) if project_id is not None else None
    if rules is None:
        raise RuntimeProfileError("프로젝트에 승인된 런타임 규칙을 찾을 수 없습니다.")
    profile_id = selection.profile_id if selection.mode == "manual" else rules.automatic.get(capability)
    if profile_id is None or profile_id not in rules.allowed_profiles:
        raise RuntimeProfileError("이 작업에 사용할 수 있는 프로젝트 런타임 프로필이 없습니다.")
    profile = resolve_runtime_profile(role_id, profile_id=profile_id, settings=settings)
    if profile.capability != capability:
        raise RuntimeProfileError("지정한 프로필이 작업에 필요한 기능을 지원하지 않습니다.")
    if capability == "workspace_read" and rules.workspace is None:
        raise RuntimeProfileError("프로젝트에 승인된 읽기 전용 스냅샷을 지정해 주세요.")
    return profile, rules.workspace if capability == "workspace_read" else None
