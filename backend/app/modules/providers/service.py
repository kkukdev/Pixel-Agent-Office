"""공급자 키·모델 조회 및 역할별 모델·실행 한도 설정 유스케이스"""

from pydantic import TypeAdapter, ValidationError

from app.infrastructure.llm.llm_providers import (
    LLM_PROVIDERS,
    PROBE_LLM_TIMEOUT_SECONDS,
    complete_model_text,
    list_provider_models,
    provider_has_key,
    validate_provider_key,
)
from app.infrastructure.llm.provider_secrets import save_provider_key
from app.modules.agents.agent_settings import (
    AgentRoleNotFoundError,
    load_agent_settings,
    save_role_parallel_limit as save_role_parallel_limit,
)
from app.modules.providers.provider_settings import (
    ModelId,
    ProviderId,
    RoleModels,
    load_provider_settings,
    save_role_models,
)
from app.modules.providers.schemas import ModelSettingsView, ProviderView, RoleModelView
from app.modules.scheduling.scheduler_settings import (
    ModelRunLimit,
    SchedulerSettings,
    load_scheduler_settings,
    save_scheduler_settings,
)


_model_id = TypeAdapter(ModelId)


def get_model_settings() -> ModelSettingsView:
    """공급자 키 등록 여부와 역할별 모델·좌석·실행 한도 통합 조회"""
    settings = load_provider_settings()
    agents = load_agent_settings()
    scheduler = load_scheduler_settings()
    keys = {provider_id: provider_has_key(provider_id) for provider_id in LLM_PROVIDERS}

    return ModelSettingsView(
        nvidia_key_configured=keys["nvidia"],
        max_concurrent_tasks=scheduler.max_concurrent_tasks,
        model_max_parallel_runs=scheduler.model_limits_for("nvidia"),
        providers=[
            ProviderView(
                provider_id=provider_id, label=provider.label, key_configured=keys[provider_id],
                model_max_parallel_runs=scheduler.model_limits_for(provider_id),
            )
            for provider_id, provider in LLM_PROVIDERS.items()
        ],
        roles=[
            RoleModelView(
                role_id=role.role_id,
                label=role.label,
                max_parallel_runs=role.max_parallel_runs,
                seat_count=len(role.seats),
                models=settings.for_role(role.role_id),
            )
            for role in agents.roles
        ],
    )


def replace_provider_key(provider_id: str, api_key: str) -> None:
    """공급자에서 확인한 새 키만 공용 시크릿 파일에 저장"""
    validate_provider_key(provider_id, api_key)
    save_provider_key(LLM_PROVIDERS[provider_id].api_key_env, api_key)


def clear_provider_key(provider_id: str) -> None:
    """공용 시크릿 파일에서 지정 공급자 키를 빈 값으로 갱신"""
    save_provider_key(LLM_PROVIDERS[provider_id].api_key_env, "")


def get_provider_models(provider_id: str) -> list[ModelId]:
    """공급자 모델 카탈로그에서 유효한 모델 ID만 반환"""
    model_ids = list_provider_models(provider_id)
    catalog: list[ModelId] = []
    for model_id in model_ids:
        try:
            catalog.append(_model_id.validate_python(model_id))
        except ValidationError:
            continue
    return catalog


def probe_provider_model(provider_id: str, model_id: ModelId, max_tokens: int | None) -> None:
    """입력 토큰 한도 또는 공급자 기본값으로 짧은 텍스트 응답 확인"""
    complete_model_text(
        provider_id, model_id,
        [{"role": "user", "content": "Reply briefly with OK."}],
        max_tokens=max_tokens if max_tokens is not None else LLM_PROVIDERS[provider_id].probe_max_tokens,
        timeout_seconds=PROBE_LLM_TIMEOUT_SECONDS,
        direct=True,
    )


def save_scheduler_limits(
    max_concurrent_tasks: int,
    provider_model_max_parallel_runs: dict[ProviderId, dict[ModelId, ModelRunLimit]],
) -> None:
    """전역 한도와 공급자별 모델 한도를 기존 스케줄러 저장소에 반영"""
    save_scheduler_settings(
        SchedulerSettings(
            max_concurrent_tasks=max_concurrent_tasks,
            model_max_parallel_runs={},
            provider_model_max_parallel_runs=provider_model_max_parallel_runs,
        )
    )


def set_role_models(role_id: str, models: RoleModels) -> None:
    """오피스에 등록된 역할인지 확인하고 주·예비 모델 저장"""
    if all(role.role_id != role_id for role in load_agent_settings().roles):
        raise AgentRoleNotFoundError("오피스에 설정된 역할을 찾을 수 없습니다.")
    save_role_models(role_id, models)
