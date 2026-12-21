"""역할별 LLM 공급자·모델 참조 설정 로드 및 원자적 저장 모듈"""

from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError, ValidationInfo, field_validator, model_validator
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from app.infrastructure.llm.exaone import K_EXAONE_MODEL_ID
from app.infrastructure.llm.gemini import normalize_gemini_model_id
from app.infrastructure.llm.llm_providers import DEFAULT_PROVIDER_ID, LLM_PROVIDERS
from app.infrastructure.llm.nvidia import NEMOTRON_LIGHTNING_MODEL
from app.core.paths import PROJECT_ROOT


PROVIDER_SETTINGS_PATH = PROJECT_ROOT / "config" / "providers.yaml"
MIN_MODEL_MAX_TOKENS = 128
MAX_MODEL_MAX_TOKENS = 131072
RoleId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]*$")]
ProviderId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]*$")]
ModelId = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$", max_length=200)]
ModelMaxTokens = Annotated[int, Field(ge=MIN_MODEL_MAX_TOKENS, le=MAX_MODEL_MAX_TOKENS)]
_write_lock = Lock()


class ProviderSettingsError(ValueError):
    """공급자·모델 설정 로드 또는 저장 실패 예외"""


class ModelReference(BaseModel):
    """공급자·모델 ID·선택적 최대 출력 토큰 참조 모델"""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    provider: ProviderId
    model_id: ModelId
    max_tokens: ModelMaxTokens | None = None

    @field_validator("provider")
    @classmethod
    def registered_provider(cls, provider: str) -> str:
        """등록된 LLM 공급자 ID 여부 검증

        Args:
            provider: 검증할 공급자 ID

        Returns:
            검증된 공급자 ID

        Raises:
            ValueError: 미등록 공급자 ID인 경우 발생
        """
        if provider not in LLM_PROVIDERS:
            raise ValueError("지원하는 LLM 공급자를 지정해 주세요.")
        return provider

    @field_validator("model_id")
    @classmethod
    def normalize_model_id(cls, model_id: str, info: ValidationInfo) -> str:
        """공급자 규격에 맞춘 모델 ID 정규화 및 허용 모델 검증

        Args:
            model_id: 입력된 모델 ID
            info: 선행 검증 필드를 포함한 Pydantic 검증 컨텍스트

        Returns:
            정규화된 모델 ID

        Raises:
            ValueError: Gemini 형식 오류 또는 EXAONE 미지원 모델 ID인 경우 발생
        """
        if info.data.get("provider") == "gemini":
            return normalize_gemini_model_id(model_id)
        if info.data.get("provider") == "exaone" and model_id != K_EXAONE_MODEL_ID:
            raise ValueError(f"LG EXAONE 모델 ID는 {K_EXAONE_MODEL_ID}를 사용해 주세요.")
        return model_id

    @property
    def execution_key(self) -> str:
        """실행 임대와 체크포인트 키에 사용할 모델 식별 문자열 반환

        NVIDIA는 기존 저장 키 호환을 위해 `model_id`를 그대로 사용

        Returns:
            실행 임대·체크포인트용 모델 키
        """
        if self.provider == "nvidia":
            return self.model_id
        return f"{self.provider}|{self.model_id}"


class RoleModels(BaseModel):
    """역할별 주 모델과 선택적 예비 모델 조합 모델"""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    primary: ModelReference
    fallback: ModelReference | None = None

    @model_validator(mode="after")
    def distinct_models(self) -> "RoleModels":
        """주 모델과 예비 모델의 중복 지정 차단

        Returns:
            검증을 통과한 `RoleModels` 인스턴스

        Raises:
            ValueError: 주 모델과 예비 모델의 공급자·모델 ID가 동일한 경우 발생
        """
        if (
            self.fallback is not None
            and self.primary.provider == self.fallback.provider
            and self.primary.model_id == self.fallback.model_id
        ):
            raise ValueError("주 모델과 예비 모델은 서로 달라야 합니다.")
        return self


class ProviderSettings(BaseModel):
    """역할별 모델 매핑을 보관하는 공급자 설정 컨테이너"""

    model_config = ConfigDict(extra="forbid", strict=True)

    roles: dict[RoleId, RoleModels] = Field(default_factory=dict)

    def for_role(self, role_id: str) -> RoleModels:
        """역할 ID에 매핑된 모델 설정 또는 기본 모델 반환

        Args:
            role_id: 조회할 역할 ID

        Returns:
            역할별 `RoleModels` 또는 `DEFAULT_ROLE_MODELS`
        """
        return self.roles.get(role_id, DEFAULT_ROLE_MODELS)


DEFAULT_ROLE_MODELS = RoleModels(primary=ModelReference(provider=DEFAULT_PROVIDER_ID, model_id=NEMOTRON_LIGHTNING_MODEL))


def load_provider_settings() -> ProviderSettings:
    """`config/providers.yaml` 로드 및 파일 미존재 시 빈 설정 반환

    Returns:
        검증된 `ProviderSettings` 객체

    Raises:
        ProviderSettingsError: 파일 읽기, YAML 파싱, 스키마 검증 실패 시 발생
    """
    try:
        with PROVIDER_SETTINGS_PATH.open(encoding="utf-8") as file:
            return ProviderSettings.model_validate(YAML(typ="safe", pure=True).load(file))
    except FileNotFoundError:
        return ProviderSettings()
    except (OSError, UnicodeError, YAMLError, ValidationError):
        raise ProviderSettingsError("config/providers.yaml의 공급자와 모델 설정을 확인해 주세요.") from None


def save_role_models(role_id: str, models: RoleModels) -> None:
    """지정 역할의 모델 설정만 갱신 후 원자적 파일 교체 저장

    Args:
        role_id: 갱신할 역할 ID
        models: 저장할 주·예비 모델 설정

    Raises:
        ProviderSettingsError: 기존 설정 로드 또는 임시 파일 교체 저장 실패 시 발생
    """
    with _write_lock:
        settings = load_provider_settings()
        settings.roles[role_id] = models
        temporary_path = None
        try:
            # 워커가 불완전한 YAML을 읽지 않도록 같은 디렉토리 임시 파일로 교체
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
    """CLI 오버라이드 우선 적용 후 역할별 실행 모델 설정 결정

    Args:
        role_id: 실행 대상 역할 ID
        model_override: CLI `--model`로 명시된 NVIDIA 모델 ID(선택)

    Returns:
        작업 실행에 고정할 `RoleModels`

    Raises:
        ProviderSettingsError: 오버라이드 모델 ID가 유효하지 않거나 설정 파일 오류 시 발생
    """
    if model_override is not None:
        try:
            return RoleModels(primary=ModelReference(provider=DEFAULT_PROVIDER_ID, model_id=model_override))
        except ValidationError:
            raise ProviderSettingsError("유효한 NVIDIA 모델 ID를 지정해 주세요.") from None
    return load_provider_settings().for_role(role_id)
