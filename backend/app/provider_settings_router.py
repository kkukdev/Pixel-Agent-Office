from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, SecretStr, TypeAdapter, ValidationError
from starlette.concurrency import run_in_threadpool

from app.agent_settings import AgentSettingsError, load_agent_settings
from app.auth.github_auth import require_github_session
from app.integrations.llm import LLMProviderError
from app.integrations.llm_providers import (
    LLM_PROVIDERS,
    PROBE_LLM_TIMEOUT_SECONDS,
    complete_model_text,
    list_provider_models,
    provider_has_key,
    validate_provider_key,
)
from app.integrations.provider_secrets import save_provider_key
from app.provider_settings import (
    ModelId,
    ModelMaxTokens,
    ProviderSettingsError,
    RoleModels,
    load_provider_settings,
    save_role_models,
)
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
    max_tokens: ModelMaxTokens | None = None


class ProviderKeyUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    api_key: SecretStr


@provider_settings_router.get("", summary="역할별 공급자와 모델 설정 조회")
def read_model_settings() -> ModelSettingsView:
    try:
        settings = load_provider_settings()
        agents = load_agent_settings()
        scheduler = load_scheduler_settings()
        keys = {provider_id: provider_has_key(provider_id) for provider_id in LLM_PROVIDERS}
    except (ProviderSettingsError, AgentSettingsError, SchedulerSettingsError, LLMProviderError) as error:
        raise HTTPException(status_code=503, detail=str(error)) from None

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
                role_id=role.role_id, label=role.label, max_parallel_runs=role.max_parallel_runs,
                models=settings.for_role(role.role_id),
            )
            for role in agents.roles
        ],
    )


@provider_settings_router.put(
    "/providers/{provider_id}/key", status_code=204, summary="검증한 공급자 API 키 등록 또는 교체",
    openapi_extra={"requestBody": {
        "required": True,
        "content": {"application/json": {"schema": ProviderKeyUpdate.model_json_schema()}},
    }},
)
async def update_provider_key(
    provider_id: str,
    request: Request,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> Response:
    if action != "provider-key-update":
        raise HTTPException(status_code=403, detail="API 키 변경 요청을 확인할 수 없습니다.")
    provider = LLM_PROVIDERS.get(provider_id)
    if provider is None:
        raise HTTPException(status_code=404, detail="지원하는 LLM 공급자를 찾을 수 없습니다.")

    # 자동 검증 오류 응답에 요청 원문이 포함되지 않도록 이 경로에서 입력을 검증한다.
    try:
        update = ProviderKeyUpdate.model_validate(await request.json())
        api_key = update.api_key.get_secret_value().strip()
    except ValueError:
        raise HTTPException(status_code=422, detail="API 키를 확인해 주세요.") from None
    if not 1 <= len(api_key) <= 2048 or not all("!" <= char <= "~" for char in api_key):
        raise HTTPException(status_code=422, detail="API 키를 확인해 주세요.")

    try:
        await run_in_threadpool(validate_provider_key, provider_id, api_key)
        await run_in_threadpool(save_provider_key, provider.api_key_env, api_key)
    except LLMProviderError as error:
        status_code, detail = {
            "authentication": (422, "공급자가 API 키 또는 접근 권한을 확인하지 못했습니다."),
            "invalid_request": (422, "공급자가 API 키 확인 요청을 거절했습니다."),
            "rate_limit": (429, "공급자 요청 한도에 도달했습니다. 잠시 후 다시 시도해 주세요."),
            "configuration": (503, "공급자 API 키 설정 파일에 저장할 수 없습니다."),
        }.get(error.code, (502, "공급자 응답을 확인하지 못했습니다. 잠시 후 다시 시도해 주세요."))
        raise HTTPException(status_code=status_code, detail=detail) from None
    return Response(status_code=204)


@provider_settings_router.delete("/providers/{provider_id}/key", status_code=204, summary="공급자 API 키 삭제")
def delete_provider_key(
    provider_id: str,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> Response:
    if action != "provider-key-delete":
        raise HTTPException(status_code=403, detail="API 키 삭제 요청을 확인할 수 없습니다.")
    provider = LLM_PROVIDERS.get(provider_id)
    if provider is None:
        raise HTTPException(status_code=404, detail="지원하는 LLM 공급자를 찾을 수 없습니다.")
    try:
        save_provider_key(provider.api_key_env, "")
    except LLMProviderError as error:
        raise HTTPException(status_code=503, detail=str(error)) from None
    return Response(status_code=204)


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
        max_tokens = (
            request.max_tokens
            if request.max_tokens is not None
            else LLM_PROVIDERS[provider_id].probe_max_tokens
        )
        complete_model_text(
            provider_id, request.model_id,
            [{"role": "user", "content": "Reply briefly with OK."}],
            max_tokens=max_tokens,
            timeout_seconds=PROBE_LLM_TIMEOUT_SECONDS,
            direct=True,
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
