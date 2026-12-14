from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError, ValidationInfo, field_validator, model_validator
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from app.integrations.exaone import K_EXAONE_MODEL_ID
from app.integrations.gemini import normalize_gemini_model_id
from app.integrations.llm_providers import DEFAULT_PROVIDER_ID, LLM_PROVIDERS
from app.integrations.nvidia import NEMOTRON_LIGHTNING_MODEL
from app.paths import PROJECT_ROOT


PROVIDER_SETTINGS_PATH = PROJECT_ROOT / "config" / "providers.yaml"
MIN_MODEL_MAX_TOKENS = 128
MAX_MODEL_MAX_TOKENS = 131072
RoleId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]*$")]
ProviderId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]*$")]
ModelId = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$", max_length=200)]
ModelMaxTokens = Annotated[int, Field(ge=MIN_MODEL_MAX_TOKENS, le=MAX_MODEL_MAX_TOKENS)]
_write_lock = Lock()


class ProviderSettingsError(ValueError):
    """공급자 설정을 읽거나 저장할 수 없다."""


class ModelReference(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    provider: ProviderId
    model_id: ModelId
    max_tokens: ModelMaxTokens | None = None

    @field_validator("provider")
    @classmethod
    def registered_provider(cls, provider: str) -> str:
        if provider not in LLM_PROVIDERS:
            raise ValueError("지원하는 LLM 공급자를 지정해 주세요.")
        return provider

    @field_validator("model_id")
    @classmethod
    def normalize_model_id(cls, model_id: str, info: ValidationInfo) -> str:
        if info.data.get("provider") == "gemini":
            return normalize_gemini_model_id(model_id)
        if info.data.get("provider") == "exaone" and model_id != K_EXAONE_MODEL_ID:
            raise ValueError(f"LG EXAONE 모델 ID는 {K_EXAONE_MODEL_ID}를 사용해 주세요.")
        return model_id

    @property
    def execution_key(self) -> str:
        """NVIDIA의 저장된 실행 임대와 체크포인트 키를 유지한다."""
        if self.provider == "nvidia":
            return self.model_id
        return f"{self.provider}|{self.model_id}"


class RoleModels(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    primary: ModelReference
    fallback: ModelReference | None = None

    @model_validator(mode="after")
    def distinct_models(self) -> "RoleModels":
        if (
            self.fallback is not None
            and self.primary.provider == self.fallback.provider
            and self.primary.model_id == self.fallback.model_id
        ):
            raise ValueError("주 모델과 예비 모델은 서로 달라야 합니다.")
        return self


class ProviderSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    roles: dict[RoleId, RoleModels] = Field(default_factory=dict)

    def for_role(self, role_id: str) -> RoleModels:
        return self.roles.get(role_id, DEFAULT_ROLE_MODELS)


DEFAULT_ROLE_MODELS = RoleModels(primary=ModelReference(provider=DEFAULT_PROVIDER_ID, model_id=NEMOTRON_LIGHTNING_MODEL))


def load_provider_settings() -> ProviderSettings:
    """설정 파일이 없으면 역할별 기본값을 사용할 수 있게 빈 설정을 반환한다."""
    try:
        with PROVIDER_SETTINGS_PATH.open(encoding="utf-8") as file:
            return ProviderSettings.model_validate(YAML(typ="safe", pure=True).load(file))
    except FileNotFoundError:
        return ProviderSettings()
    except (OSError, UnicodeError, YAMLError, ValidationError):
        raise ProviderSettingsError("config/providers.yaml의 공급자와 모델 설정을 확인해 주세요.") from None


def save_role_models(role_id: str, models: RoleModels) -> None:
    """한 역할만 수정하고 워커가 쓰기 도중의 설정 파일을 읽지 않게 교체한다."""
    with _write_lock:
        settings = load_provider_settings()
        settings.roles[role_id] = models
        temporary_path = None
        try:
            with NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=PROVIDER_SETTINGS_PATH.parent, delete=False,
            ) as temporary:
                temporary_path = Path(temporary.name)
                YAML(typ="safe", pure=True).dump(settings.model_dump(mode="json"), temporary)
            temporary_path.replace(PROVIDER_SETTINGS_PATH)
        except (OSError, YAMLError):
            raise ProviderSettingsError("모델 설정을 저장할 수 없습니다.") from None
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)


def resolve_role_models(role_id: str, model_override: str | None) -> RoleModels:
    """명시한 CLI 모델을 우선하고, 일반 실행에서는 작업 시작 시 역할 모델을 고정한다."""
    if model_override is not None:
        try:
            return RoleModels(primary=ModelReference(provider=DEFAULT_PROVIDER_ID, model_id=model_override))
        except ValidationError:
            raise ProviderSettingsError("유효한 NVIDIA 모델 ID를 지정해 주세요.") from None
    return load_provider_settings().for_role(role_id)
