"""기존 역할별 API 모델과 선택적 런타임 프로필 YAML의 호환 조회"""

from typing import Literal

from pydantic import Field, ValidationError
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from app.core.paths import PROJECT_ROOT
from app.modules.providers.provider_settings import RoleModels, resolve_role_models
from app.modules.runtimes.contracts import ProfileId, RuntimeContract, RuntimeProfile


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


class RuntimeProfileSettings(RuntimeContract):
    """프로필 ID를 명명된 런타임 정의에 연결하는 설정"""

    profiles: dict[ProfileId, RuntimeProfileDefinition] = Field(default_factory=dict)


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
) -> RuntimeProfile:
    """기본 API는 기존 YAML 해석을 재사용하고 지정된 프로필만 독립 설정에서 조회"""
    if profile_id == DEFAULT_API_PROFILE:
        return ApiRuntimeProfile(profile_id=profile_id, models=resolve_role_models(role_id, model_override))

    definition = load_runtime_profiles().profiles.get(profile_id)
    if definition is None:
        raise RuntimeProfileError("지정한 런타임 프로필을 찾을 수 없습니다.")
    if definition.runtime == "api":
        return ApiRuntimeProfile(profile_id=profile_id, models=resolve_role_models(role_id, model_override))
    if model_override is not None:
        raise RuntimeProfileError("기존 API 모델 오버라이드는 CLI 프로필에 적용할 수 없습니다.")
    return RuntimeProfile(profile_id=profile_id, runtime=definition.runtime)
