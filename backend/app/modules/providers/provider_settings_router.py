"""공급자 API 키, 모델 카탈로그, 역할 모델 및 동시 실행 한도 관리 라우터 모듈"""

from time import monotonic
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr, TypeAdapter, ValidationError, field_validator
from starlette.concurrency import run_in_threadpool

from app.modules.agents.agent_settings import (
    AgentRoleLimitError,
    AgentRoleNotFoundError,
    AgentSettingsError,
    load_agent_settings,
    save_role_parallel_limit,
)
from app.modules.auth.github_auth import require_github_session
from app.infrastructure.llm.gemini import normalize_gemini_model_id
from app.infrastructure.llm.llm import LLMProviderError
from app.infrastructure.llm.llm_providers import (
    LLM_PROVIDERS,
    PROBE_LLM_TIMEOUT_SECONDS,
    complete_model_text,
    list_provider_models,
    provider_has_key,
    validate_provider_key,
)
from app.infrastructure.llm.provider_secrets import save_provider_key
from app.core.operational_log import log_event
from app.modules.providers.provider_settings import (
    ModelId,
    ModelMaxTokens,
    ProviderId,
    ProviderSettingsError,
    RoleModels,
    load_provider_settings,
    save_role_models,
)
from app.tasks.scheduler_settings import (
    ModelRunLimit,
    SchedulerSettings,
    SchedulerSettingsError,
    load_scheduler_settings,
    save_scheduler_settings,
)


provider_settings_router = APIRouter(prefix="/api/model-settings", dependencies=[Depends(require_github_session)])
_model_id = TypeAdapter(ModelId)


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


@provider_settings_router.get("", summary="역할별 공급자와 모델 설정 조회")
def read_model_settings() -> ModelSettingsView:
    """공급자 키 상태, 전역·모델 한도, 역할별 모델·좌석 수 통합 조회

    Returns:
        전체 모델·스케줄러 설정을 담은 `ModelSettingsView`

    Raises:
        HTTPException: 설정 파일 또는 키 저장소 읽기 실패 시 `503`
    """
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
                role_id=role.role_id,
                label=role.label,
                max_parallel_runs=role.max_parallel_runs,
                seat_count=len(role.seats),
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
    """공급자 인증으로 유효성을 확인한 API 키 저장

    Args:
        provider_id: 대상 LLM 공급자 ID
        request: JSON 본문에서 API 키를 수동 검증할 요청 객체
        action: CSRF 방어용 `X-Office-Action` 헤더 값

    Returns:
        저장 완료 시 `204 No Content`

    Raises:
        HTTPException: 헤더 불일치(`403`), 미지원 공급자(`404`), 형식·인증 오류(`422`),
            요청 한도 초과(`429`), 업스트림 오류(`502`), 저장 오류(`503`)
    """
    if action != "provider-key-update":
        raise HTTPException(status_code=403, detail="API 키 변경 요청을 확인할 수 없습니다.")
    provider = LLM_PROVIDERS.get(provider_id)
    if provider is None:
        raise HTTPException(status_code=404, detail="지원하는 LLM 공급자를 찾을 수 없습니다.")

    # 자동 검증 오류 응답에 API 키 원문이 포함되지 않도록 직접 파싱·검증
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
        log_event(
            "provider_key_update_failed",
            provider=provider_id,
            service="model_settings",
            operation="provider_key_update",
            error_code=error.code,
            http_status=status_code,
        )
        raise HTTPException(status_code=status_code, detail=detail) from None
    log_event("provider_key_updated", provider=provider_id, service="model_settings", status="saved")
    return Response(status_code=204)


@provider_settings_router.delete("/providers/{provider_id}/key", status_code=204, summary="공급자 API 키 삭제")
def delete_provider_key(
    provider_id: str,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> Response:
    """저장된 공급자 API 키 비우기 처리

    Args:
        provider_id: 대상 LLM 공급자 ID
        action: CSRF 방어용 `X-Office-Action` 헤더 값

    Returns:
        삭제 완료 시 `204 No Content`

    Raises:
        HTTPException: 헤더 불일치(`403`), 미지원 공급자(`404`), 저장 실패(`503`)
    """
    if action != "provider-key-delete":
        raise HTTPException(status_code=403, detail="API 키 삭제 요청을 확인할 수 없습니다.")
    provider = LLM_PROVIDERS.get(provider_id)
    if provider is None:
        raise HTTPException(status_code=404, detail="지원하는 LLM 공급자를 찾을 수 없습니다.")
    try:
        save_provider_key(provider.api_key_env, "")
    except LLMProviderError as error:
        log_event(
            "provider_key_delete_failed",
            provider=provider_id,
            service="model_settings",
            operation="provider_key_delete",
            error_code=error.code,
            http_status=503,
        )
        raise HTTPException(status_code=503, detail=str(error)) from None
    log_event("provider_key_deleted", provider=provider_id, service="model_settings", status="deleted")
    return Response(status_code=204)


@provider_settings_router.get("/{provider_id}/models", summary="공급자의 모델 목록 조회")
def read_provider_models(provider_id: str) -> list[ModelId]:
    """공급자 카탈로그에서 유효한 모델 ID 목록만 필터링해 반환

    Args:
        provider_id: 조회 대상 LLM 공급자 ID

    Returns:
        `ModelId` 형식 검증을 통과한 모델 ID 목록

    Raises:
        HTTPException: 미지원 공급자(`404`), 키 미설정(`503`), 외부 조회 실패(`502`)
    """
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
    """단문 프롬프트 호출로 공급자 모델의 텍스트 응답 정상 여부 확인

    Args:
        provider_id: 테스트 대상 LLM 공급자 ID
        request: 모델 ID 및 선택적 `max_tokens` 설정
        action: CSRF 방어용 `X-Office-Action` 헤더 값

    Returns:
        응답 확인 성공 시 `204 No Content`

    Raises:
        HTTPException: 미지원 공급자(`404`), 헤더 불일치(`403`), 키 미설정(`503`),
            요청 한도 초과(`429`), 업스트림 실패(`502`)
    """
    if provider_id not in LLM_PROVIDERS:
        raise HTTPException(status_code=404, detail="지원하는 LLM 공급자를 찾을 수 없습니다.")
    if action != f"{provider_id}-model-test":
        raise HTTPException(status_code=403, detail="모델 테스트 요청을 확인할 수 없습니다.")
    started_at = monotonic()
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
        log_event(
            "provider_model_test_failed",
            provider=provider_id,
            model_id=request.model_id,
            service=provider_id,
            operation="model_probe",
            error_code=error.code,
            http_status=status_code,
            elapsed_ms=round((monotonic() - started_at) * 1000),
        )
        raise HTTPException(status_code=status_code, detail=str(error)) from None
    log_event(
        "provider_model_tested",
        provider=provider_id,
        model_id=request.model_id,
        service=provider_id,
        operation="model_probe",
        status="ok",
        elapsed_ms=round((monotonic() - started_at) * 1000),
    )
    return Response(status_code=204)


@provider_settings_router.put("/scheduler", status_code=204, summary="전역 및 모델별 동시 실행 한도 저장")
def update_scheduler_settings(
    update: SchedulerSettingsUpdate,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> Response:
    """전역 한도와 공급자별 모델 동시 실행 한도를 `config/scheduler.yaml`에 저장

    구버전 NVIDIA 전용 `model_max_parallel_runs`는 `provider_model_max_parallel_runs`로 일원화

    Args:
        update: 검증된 전역·모델 한도 요청 객체
        action: CSRF 방어용 `X-Office-Action` 헤더 값

    Returns:
        저장 완료 시 `204 No Content`

    Raises:
        HTTPException: 헤더 불일치(`403`), 파일 저장 실패(`503`)
    """
    if action != "scheduler-settings-update":
        raise HTTPException(status_code=403, detail="스케줄러 설정 변경 요청을 확인할 수 없습니다.")
    try:
        save_scheduler_settings(
            SchedulerSettings(
                max_concurrent_tasks=update.max_concurrent_tasks,
                model_max_parallel_runs={},
                provider_model_max_parallel_runs=update.provider_model_max_parallel_runs,
            )
        )
    except SchedulerSettingsError as error:
        log_event(
            "scheduler_settings_update_failed",
            service="model_settings",
            operation="scheduler_settings_update",
            error_type=type(error).__name__,
            http_status=503,
        )
        raise HTTPException(status_code=503, detail=str(error)) from None
    log_event("scheduler_settings_updated", service="model_settings", status="saved")
    return Response(status_code=204)


@provider_settings_router.put("/roles/{role_id}", status_code=204, summary="역할별 주 모델과 예비 모델 저장")
def update_role_models(
    role_id: str,
    models: RoleModels,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> Response:
    """지정 역할의 주·예비 모델 설정을 `config/providers.yaml`에 저장

    Args:
        role_id: 설정을 변경할 역할 ID
        models: 검증된 주·예비 모델 조합
        action: CSRF 방어용 `X-Office-Action` 헤더 값

    Returns:
        저장 완료 시 `204 No Content`

    Raises:
        HTTPException: 헤더 불일치(`403`), 역할 미존재(`404`), 설정 파일 오류(`503`)
    """
    if action != "role-models-update":
        raise HTTPException(status_code=403, detail="모델 설정 변경 요청을 확인할 수 없습니다.")
    try:
        if all(role.role_id != role_id for role in load_agent_settings().roles):
            raise HTTPException(status_code=404, detail="오피스에 설정된 역할을 찾을 수 없습니다.")
        save_role_models(role_id, models)
    except (ProviderSettingsError, AgentSettingsError) as error:
        log_event(
            "role_models_update_failed",
            role_id=role_id,
            service="model_settings",
            operation="role_models_update",
            error_type=type(error).__name__,
            http_status=503,
        )
        raise HTTPException(status_code=503, detail=str(error)) from None
    log_event(
        "role_models_updated",
        role_id=role_id,
        provider=models.primary.provider,
        model_id=models.primary.model_id,
        service="model_settings",
        status="saved",
    )
    return Response(status_code=204)


@provider_settings_router.put(
    "/roles/{role_id}/parallel-limit",
    status_code=204,
    summary="역할별 동시 실행 한도 저장",
)
def update_role_parallel_limit(
    role_id: str,
    update: RoleParallelLimitUpdate,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> Response:
    """지정 역할의 동시 실행 한도를 배정 좌석 수 범위에서 검증 후 저장

    Args:
        role_id: 한도를 변경할 역할 ID
        update: 새 역할 동시 실행 한도 요청 객체
        action: CSRF 방어용 `X-Office-Action` 헤더 값

    Returns:
        저장 완료 시 `204 No Content`

    Raises:
        HTTPException: 헤더 불일치(`403`), 역할 미존재(`404`), 좌석 수 초과·음수(`422`), 저장 오류(`503`)
    """
    if action != "role-parallel-limit-update":
        raise HTTPException(status_code=403, detail="역할 동시 실행 한도 변경 요청을 확인할 수 없습니다.")
    try:
        save_role_parallel_limit(role_id, update.max_parallel_runs)
    except AgentRoleNotFoundError as error:
        log_event(
            "role_parallel_limit_update_failed",
            role_id=role_id,
            service="model_settings",
            operation="role_parallel_limit_update",
            error_type=type(error).__name__,
            http_status=404,
        )
        raise HTTPException(status_code=404, detail=str(error)) from None
    except AgentRoleLimitError as error:
        log_event(
            "role_parallel_limit_update_failed",
            role_id=role_id,
            service="model_settings",
            operation="role_parallel_limit_update",
            error_type=type(error).__name__,
            http_status=422,
        )
        raise HTTPException(status_code=422, detail=str(error)) from None
    except AgentSettingsError as error:
        log_event(
            "role_parallel_limit_update_failed",
            role_id=role_id,
            service="model_settings",
            operation="role_parallel_limit_update",
            error_type=type(error).__name__,
            http_status=503,
        )
        raise HTTPException(status_code=503, detail=str(error)) from None
    log_event("role_parallel_limit_updated", role_id=role_id, service="model_settings", status="saved")
    return Response(status_code=204)
