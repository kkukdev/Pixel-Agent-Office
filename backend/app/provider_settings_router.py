from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError

from app.agent_settings import AgentSettingsError, load_agent_settings
from app.auth.github_auth import require_github_session
from app.integrations.llm import LLMProviderError
from app.integrations.llm_providers import LLM_PROVIDERS, complete_model_text, list_provider_models, provider_has_key
from app.provider_settings import ModelId, ProviderSettingsError, RoleModels, load_provider_settings, save_role_models
from app.tasks.scheduler_settings import SchedulerSettingsError, load_scheduler_settings


provider_settings_router = APIRouter(prefix="/api/model-settings", dependencies=[Depends(require_github_session)])
_model_id = TypeAdapter(ModelId)


class RoleModelView(BaseModel):
    role_id: str
    label: str
    max_parallel_runs: int
    models: RoleModels


class ProviderView(BaseModel):
    provider_id: str
    label: str
    key_configured: bool
    model_max_parallel_runs: dict[str, int]


class ModelSettingsView(BaseModel):
    nvidia_key_configured: bool
    max_concurrent_tasks: int
    model_max_parallel_runs: dict[str, int]
    providers: list[ProviderView]
    roles: list[RoleModelView]


class ModelTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    model_id: ModelId


@provider_settings_router.get("", summary="역할별 공급자와 모델 설정 조회")
def read_model_settings() -> ModelSettingsView:
    try:
        settings = load_provider_settings()
        agents = load_agent_settings()
        scheduler = load_scheduler_settings()
    except (ProviderSettingsError, AgentSettingsError, SchedulerSettingsError) as error:
        raise HTTPException(status_code=503, detail=str(error)) from None

    return ModelSettingsView(
        nvidia_key_configured=provider_has_key("nvidia"),
        max_concurrent_tasks=scheduler.max_concurrent_tasks,
        model_max_parallel_runs=scheduler.model_limits_for("nvidia"),
        providers=[
            ProviderView(
                provider_id=provider_id, label=provider.label, key_configured=provider_has_key(provider_id),
                model_max_parallel_runs=scheduler.model_limits_for(provider_id),
            )
            for provider_id, provider in LLM_PROVIDERS.items()
        ],
        roles=[
            RoleModelView(
                role_id=role.role_id, label=role.label, max_parallel_runs=role.max_parallel_runs,
                models=settings.for_role(role.role_id),
            )
            for role in agents.roles
        ],
    )


@provider_settings_router.get("/{provider_id}/models", summary="공급자의 모델 목록 조회")
def read_provider_models(provider_id: str) -> list[ModelId]:
    if provider_id not in LLM_PROVIDERS:
        raise HTTPException(status_code=404, detail="지원하는 LLM 공급자를 찾을 수 없습니다.")
    try:
        model_ids = list_provider_models(provider_id)
    except LLMProviderError as error:
        raise HTTPException(status_code=503 if error.code == "configuration" else 502, detail=str(error)) from None
    catalog = []
    for model_id in model_ids:
        try:
            catalog.append(_model_id.validate_python(model_id))
        except ValidationError:
            continue
    return catalog


@provider_settings_router.post("/{provider_id}/test", status_code=204, summary="공급자의 모델 텍스트 응답 확인")
def test_provider_model(
    provider_id: str,
    request: ModelTestRequest,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> Response:
    if provider_id not in LLM_PROVIDERS:
        raise HTTPException(status_code=404, detail="지원하는 LLM 공급자를 찾을 수 없습니다.")
    if action != f"{provider_id}-model-test":
        raise HTTPException(status_code=403, detail="모델 테스트 요청을 확인할 수 없습니다.")
    try:
        complete_model_text(
            provider_id, request.model_id,
            [{"role": "user", "content": "Reply briefly with OK."}],
            max_tokens=LLM_PROVIDERS[provider_id].probe_max_tokens, direct=True,
        )
    except LLMProviderError as error:
        status_code = {"configuration": 503, "rate_limit": 429}.get(error.code, 502)
        raise HTTPException(status_code=status_code, detail=str(error)) from None
    return Response(status_code=204)


@provider_settings_router.put("/roles/{role_id}", status_code=204, summary="역할별 주 모델과 예비 모델 저장")
def update_role_models(
    role_id: str,
    models: RoleModels,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> Response:
    if action != "role-models-update":
        raise HTTPException(status_code=403, detail="모델 설정 변경 요청을 확인할 수 없습니다.")
    try:
        if all(role.role_id != role_id for role in load_agent_settings().roles):
            raise HTTPException(status_code=404, detail="오피스에 설정된 역할을 찾을 수 없습니다.")
        save_role_models(role_id, models)
    except (ProviderSettingsError, AgentSettingsError) as error:
        raise HTTPException(status_code=503, detail=str(error)) from None
    return Response(status_code=204)
