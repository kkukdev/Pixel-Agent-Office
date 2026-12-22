"""공급자·모델 설정 HTTP 요청 및 응답 모델"""

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from app.infrastructure.llm.gemini import normalize_gemini_model_id
from app.infrastructure.llm.llm_providers import LLM_PROVIDERS
from app.modules.providers.provider_settings import ModelId, ModelMaxTokens, ProviderId, RoleModels
from app.modules.scheduling.scheduler_settings import ModelRunLimit


class RoleModelView(BaseModel):
    """역할별 동시 실행 한도·좌석 수·모델 설정 응답 모델"""

    role_id: str
    label: str
    max_parallel_runs: int
    seat_count: int
    models: RoleModels


class ProviderView(BaseModel):
    """공급자 키 등록 여부와 모델별 동시 실행 한도 응답 모델"""

    provider_id: str
    label: str
    key_configured: bool
    model_max_parallel_runs: dict[str, int]


class ModelSettingsView(BaseModel):
    """모델 설정 화면 전체 조회 응답 모델"""

    nvidia_key_configured: bool
    max_concurrent_tasks: int
    model_max_parallel_runs: dict[str, int]
    providers: list[ProviderView]
    roles: list[RoleModelView]


class ModelTestRequest(BaseModel):
    """공급자 모델 텍스트 응답 확인 요청 모델"""

    model_config = ConfigDict(extra="forbid", strict=True)

    model_id: ModelId
    max_tokens: ModelMaxTokens | None = None


class ProviderKeyUpdate(BaseModel):
    """공급자 API 키 등록·교체 요청 모델"""

    model_config = ConfigDict(extra="forbid", strict=True)

    api_key: SecretStr


class SchedulerSettingsUpdate(BaseModel):
    """전역 및 공급자별 모델 동시 실행 한도 저장 요청 모델"""

    model_config = ConfigDict(extra="forbid", strict=True)

    max_concurrent_tasks: int = Field(ge=1, le=2**63 - 1)
    provider_model_max_parallel_runs: dict[ProviderId, dict[ModelId, ModelRunLimit]] = Field(
        default_factory=dict
    )

    @field_validator("provider_model_max_parallel_runs")
    @classmethod
    def validate_provider_model_limits(
        cls,
        value: dict[str, dict[str, int]],
    ) -> dict[str, dict[str, int]]:
        """등록된 공급자 여부와 Gemini 모델 ID 정규화·중복 검증

        Args:
            value: 공급자별 모델 한도 중첩 딕셔너리

        Returns:
            정규화 및 빈 공급자 항목이 제거된 한도 매핑

        Raises:
            ValueError: 미등록 공급자 또는 정규화 후 중복 모델 ID 발견 시 발생
        """
        normalized: dict[str, dict[str, int]] = {}
        for provider_id, limits in value.items():
            if provider_id not in LLM_PROVIDERS:
                raise ValueError("지원하는 LLM 공급자를 지정해 주세요.")
            provider_limits: dict[str, int] = {}
            for model_id, limit in limits.items():
                canonical_id = normalize_gemini_model_id(model_id) if provider_id == "gemini" else model_id
                if canonical_id in provider_limits:
                    raise ValueError(f"중복된 모델 ID가 있습니다: {canonical_id}")
                provider_limits[canonical_id] = limit
            if provider_limits:
                normalized[provider_id] = provider_limits
        return normalized


class RoleParallelLimitUpdate(BaseModel):
    """역할별 동시 실행 한도 저장 요청 모델"""

    model_config = ConfigDict(extra="forbid", strict=True)

    max_parallel_runs: int = Field(ge=0, le=2**63 - 1)
