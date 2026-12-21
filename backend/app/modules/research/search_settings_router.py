"""웹 검색 공급자 API 키, 연결 테스트 및 역할별 기본 검색 정책 관리 라우터 모듈"""

from time import monotonic
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator
from starlette.concurrency import run_in_threadpool

from app.modules.agents.agent_settings import AgentSettingsError, load_agent_settings
from app.modules.auth.github_auth import require_github_session
from app.infrastructure.search.web_search import (
    PROBE_SEARCH_QUERY,
    WebSearchError,
    save_search_provider_key,
    search_provider_has_key,
    search_web,
    validate_search_key,
)
from app.core.operational_log import log_event
from app.modules.providers.provider_settings import RoleId
from app.modules.research.search_settings import (
    DEFAULT_EXTRACT_ENABLED,
    DEFAULT_EXTRACT_MAX_CHARS_PER_URL,
    DEFAULT_EXTRACT_MAX_URLS,
    DEFAULT_EXTRACT_TOTAL_MAX_CHARS,
    DEFAULT_SEARCH_MAX_PIPELINE_SECONDS,
    DEFAULT_SEARCH_MAX_ROUNDS,
    DEFAULT_SEARCH_MAX_TOTAL_QUERIES,
    SEARCH_PROVIDERS,
    SearchProviderId,
    SearchSettings,
    SearchSettingsError,
    WebSearchMode,
    load_search_settings,
    save_search_settings,
)


search_settings_router = APIRouter(
    prefix="/api/search-settings",
    dependencies=[Depends(require_github_session)],
)


class SearchProviderView(BaseModel):
    """웹 검색 공급자 표시 정보 및 키 등록 여부 응답 모델"""

    provider_id: SearchProviderId
    label: str
    key_configured: bool


class RoleSearchPolicyView(BaseModel):
    """에이전트 역할별 기본 웹 검색 모드 응답 모델"""

    role_id: str
    label: str
    default_mode: WebSearchMode


class SearchSettingsView(BaseModel):
    """웹 검색 설정 화면 전체 조회 응답 모델"""

    providers: list[SearchProviderView]
    provider_order: list[SearchProviderId]
    max_results: int
    timeout_seconds: int
    extract_enabled: bool
    extract_max_urls: int
    extract_max_chars_per_url: int
    extract_total_max_chars: int
    max_rounds: int
    max_total_queries: int
    max_pipeline_seconds: int
    roles: list[RoleSearchPolicyView]


class SearchKeyUpdate(BaseModel):
    """웹 검색 공급자 API 키 등록·교체 요청 모델"""

    model_config = ConfigDict(extra="forbid", strict=True)

    api_key: SecretStr


class SearchTestRequest(BaseModel):
    """웹 검색 공급자 동작 테스트 요청 모델"""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    query: str = Field(default=PROBE_SEARCH_QUERY, min_length=1, max_length=200)


class SearchTestResultView(BaseModel):
    """웹 검색 공급자 테스트 실행 요약 응답 모델"""

    provider_id: SearchProviderId
    result_count: int
    elapsed_ms: int
    sample_titles: list[str]


class SearchPolicyUpdate(BaseModel):
    """웹 검색 공급자 우선순위, 결과 수·타임아웃·본문 추출 및 역할별 기본 모드 저장 요청 모델"""

    model_config = ConfigDict(extra="forbid", strict=True)

    provider_order: list[SearchProviderId] = Field(min_length=1)
    max_results: int = Field(ge=1, le=10)
    timeout_seconds: int = Field(ge=3, le=30)
    extract_enabled: bool = Field(default=DEFAULT_EXTRACT_ENABLED)
    extract_max_urls: int = Field(default=DEFAULT_EXTRACT_MAX_URLS, ge=1, le=5)
    extract_max_chars_per_url: int = Field(
        default=DEFAULT_EXTRACT_MAX_CHARS_PER_URL,
        ge=500,
        le=8000,
    )
    extract_total_max_chars: int = Field(
        default=DEFAULT_EXTRACT_TOTAL_MAX_CHARS,
        ge=2000,
        le=24000,
    )
    max_rounds: int = Field(default=DEFAULT_SEARCH_MAX_ROUNDS, ge=1, le=3)
    max_total_queries: int = Field(default=DEFAULT_SEARCH_MAX_TOTAL_QUERIES, ge=1, le=10)
    max_pipeline_seconds: int = Field(
        default=DEFAULT_SEARCH_MAX_PIPELINE_SECONDS,
        ge=20,
        le=240,
    )
    role_defaults: dict[RoleId, WebSearchMode] = Field(default_factory=dict)

    @field_validator("provider_order")
    @classmethod
    def unique_order(cls, value: list[SearchProviderId]) -> list[SearchProviderId]:
        """공급자 우선순위 중복 지정 차단"""
        if len(set(value)) != len(value):
            raise ValueError("검색 공급자 우선순위에 중복 항목을 넣을 수 없습니다.")
        return value

    @model_validator(mode="after")
    def validate_extract_budget(self) -> "SearchPolicyUpdate":
        """본문 추출 예산 및 다회전 총 쿼리 상한 교차 검증"""
        if self.extract_total_max_chars < self.extract_max_chars_per_url:
            raise ValueError("전체 본문 추출 최대 문자 수는 URL당 최대 문자 수 이상이어야 합니다.")
        if self.max_total_queries < self.max_rounds:
            raise ValueError("총 검색 쿼리 상한은 최대 재검색 회전 수 이상이어야 합니다.")
        return self


def _require_search_provider(provider_id: str) -> SearchProviderId:
    """지원되는 웹 검색 공급자 ID 확인 및 미등록 시 404 발생"""
    if provider_id not in SEARCH_PROVIDERS:
        raise HTTPException(status_code=404, detail="지원하는 웹 검색 공급자를 찾을 수 없습니다.")
    return provider_id  # type: ignore[return-value]


@search_settings_router.get("", summary="웹 검색 공급자 및 역할별 기본 정책 조회")
def read_search_settings() -> SearchSettingsView:
    """웹 검색 API 키 등록 여부, 공급자 우선순위 및 역할별 기본 검색 모드 통합 조회

    Returns:
        전체 웹 검색 설정을 담은 `SearchSettingsView`

    Raises:
        HTTPException: 설정 파일 또는 키 저장소 읽기 실패 시 `503`
    """
    try:
        settings = load_search_settings()
        agents = load_agent_settings()
        keys = {
            provider_id: search_provider_has_key(provider_id)
            for provider_id in SEARCH_PROVIDERS
        }
    except (SearchSettingsError, AgentSettingsError, WebSearchError) as error:
        raise HTTPException(status_code=503, detail=str(error)) from None

    return SearchSettingsView(
        providers=[
            SearchProviderView(
                provider_id=provider_id,
                label=spec.label,
                key_configured=keys[provider_id],
            )
            for provider_id, spec in SEARCH_PROVIDERS.items()
        ],
        provider_order=list(settings.provider_order),
        max_results=settings.max_results,
        timeout_seconds=settings.timeout_seconds,
        extract_enabled=settings.extract_enabled,
        extract_max_urls=settings.extract_max_urls,
        extract_max_chars_per_url=settings.extract_max_chars_per_url,
        extract_total_max_chars=settings.extract_total_max_chars,
        max_rounds=settings.max_rounds,
        max_total_queries=settings.max_total_queries,
        max_pipeline_seconds=settings.max_pipeline_seconds,
        roles=[
            RoleSearchPolicyView(
                role_id=role.role_id,
                label=role.label,
                default_mode=settings.mode_for_role(role.role_id),
            )
            for role in agents.roles
        ],
    )


@search_settings_router.put(
    "/providers/{provider_id}/key",
    status_code=204,
    summary="검증한 웹 검색 공급자 API 키 등록 또는 교체",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": SearchKeyUpdate.model_json_schema()}},
        }
    },
)
async def update_search_provider_key(
    provider_id: str,
    request: Request,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> Response:
    """실제 검색 프로브로 인증 유효성을 확인한 웹 검색 API 키 저장

    Args:
        provider_id: 대상 웹 검색 공급자 ID(`tavily` 또는 `brave`)
        request: JSON 본문에서 API 키를 수동 검증할 요청 객체
        action: CSRF 방어용 `X-Office-Action` 헤더 값

    Returns:
        저장 완료 시 `204 No Content`
    """
    if action != "search-provider-key-update":
        raise HTTPException(status_code=403, detail="웹 검색 API 키 변경 요청을 확인할 수 없습니다.")
    target_provider = _require_search_provider(provider_id)

    # 자동 검증 오류 응답에 API 키 원문이 포함되지 않도록 수동 파싱
    try:
        update = SearchKeyUpdate.model_validate(await request.json())
        api_key = update.api_key.get_secret_value().strip()
    except ValueError:
        raise HTTPException(status_code=422, detail="웹 검색 API 키를 확인해 주세요.") from None
    if not 1 <= len(api_key) <= 2048 or not all("!" <= char <= "~" for char in api_key):
        raise HTTPException(status_code=422, detail="웹 검색 API 키를 확인해 주세요.")

    try:
        await run_in_threadpool(validate_search_key, target_provider, api_key)
        await run_in_threadpool(save_search_provider_key, target_provider, api_key)
    except WebSearchError as error:
        status_code, detail = {
            "authentication": (422, "웹 검색 공급자가 API 키를 확인하지 못했습니다."),
            "rate_limit": (429, "웹 검색 공급자 요청 한도에 도달했습니다. 잠시 후 다시 시도해 주세요."),
            "configuration": (503, "웹 검색 API 키 설정 파일에 저장할 수 없습니다."),
        }.get(error.code, (502, "웹 검색 공급자 응답을 확인하지 못했습니다. 잠시 후 다시 시도해 주세요."))
        log_event(
            "search_provider_key_update_failed",
            provider=target_provider,
            service="search_settings",
            operation="search_provider_key_update",
            error_code=error.code,
            http_status=status_code,
        )
        raise HTTPException(status_code=status_code, detail=detail) from None

    log_event(
        "search_provider_key_updated",
        provider=target_provider,
        service="search_settings",
        status="saved",
    )
    return Response(status_code=204)


@search_settings_router.delete(
    "/providers/{provider_id}/key",
    status_code=204,
    summary="웹 검색 공급자 API 키 삭제",
)
def delete_search_provider_key(
    provider_id: str,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> Response:
    """저장된 웹 검색 공급자 API 키 비우기 처리"""
    if action != "search-provider-key-delete":
        raise HTTPException(status_code=403, detail="웹 검색 API 키 삭제 요청을 확인할 수 없습니다.")
    target_provider = _require_search_provider(provider_id)

    try:
        save_search_provider_key(target_provider, "")
    except WebSearchError as error:
        log_event(
            "search_provider_key_delete_failed",
            provider=target_provider,
            service="search_settings",
            operation="search_provider_key_delete",
            error_code=error.code,
            http_status=503,
        )
        raise HTTPException(status_code=503, detail=str(error)) from None

    log_event(
        "search_provider_key_deleted",
        provider=target_provider,
        service="search_settings",
        status="deleted",
    )
    return Response(status_code=204)


@search_settings_router.post(
    "/providers/{provider_id}/test",
    summary="웹 검색 공급자 테스트 검색 실행",
)
async def test_search_provider(
    provider_id: str,
    request: SearchTestRequest,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> SearchTestResultView:
    """등록된 웹 검색 API 키로 단건 테스트 검색 실행 및 결과 요약 반환"""
    if action != "search-provider-test":
        raise HTTPException(status_code=403, detail="웹 검색 테스트 요청을 확인할 수 없습니다.")
    target_provider = _require_search_provider(provider_id)

    started_at = monotonic()
    try:
        result = await run_in_threadpool(
            search_web,
            request.query,
            provider=target_provider,
            max_results=3,
        )
    except WebSearchError as error:
        status_code = {
            "configuration": 503,
            "authentication": 422,
            "rate_limit": 429,
            "invalid_query": 422,
        }.get(error.code, 502)
        log_event(
            "search_provider_test_failed",
            provider=target_provider,
            service="search_settings",
            operation="search_probe",
            error_code=error.code,
            http_status=status_code,
            elapsed_ms=round((monotonic() - started_at) * 1000),
        )
        raise HTTPException(status_code=status_code, detail=str(error)) from None

    elapsed_ms = round((monotonic() - started_at) * 1000)
    log_event(
        "search_provider_tested",
        provider=target_provider,
        service="search_settings",
        operation="search_probe",
        status="ok",
        elapsed_ms=elapsed_ms,
    )
    return SearchTestResultView(
        provider_id=target_provider,
        result_count=len(result.results),
        elapsed_ms=elapsed_ms,
        sample_titles=[item.title for item in result.results[:3]],
    )


@search_settings_router.put(
    "/policy",
    status_code=204,
    summary="웹 검색 공급자 우선순위 및 역할별 기본 정책 저장",
)
def update_search_policy(
    update: SearchPolicyUpdate,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> Response:
    """공급자 우선순위, 결과 한도, 제한 시간 및 역할별 기본 검색 모드를 `config/search.yaml`에 저장"""
    if action != "search-policy-update":
        raise HTTPException(status_code=403, detail="웹 검색 정책 변경 요청을 확인할 수 없습니다.")

    try:
        known_role_ids = {role.role_id for role in load_agent_settings().roles}
    except AgentSettingsError as error:
        log_event(
            "search_policy_update_failed",
            service="search_settings",
            operation="search_policy_update",
            error_type=type(error).__name__,
            http_status=503,
        )
        raise HTTPException(status_code=503, detail=str(error)) from None

    if any(role_id not in known_role_ids for role_id in update.role_defaults):
        raise HTTPException(status_code=422, detail="오피스에 설정된 에이전트 역할만 지정해 주세요.")

    try:
        save_search_settings(
            SearchSettings(
                provider_order=tuple(update.provider_order),
                max_results=update.max_results,
                timeout_seconds=update.timeout_seconds,
                extract_enabled=update.extract_enabled,
                extract_max_urls=update.extract_max_urls,
                extract_max_chars_per_url=update.extract_max_chars_per_url,
                extract_total_max_chars=update.extract_total_max_chars,
                max_rounds=update.max_rounds,
                max_total_queries=update.max_total_queries,
                max_pipeline_seconds=update.max_pipeline_seconds,
                role_defaults=update.role_defaults,
            )
        )
    except SearchSettingsError as error:
        log_event(
            "search_policy_update_failed",
            service="search_settings",
            operation="search_policy_update",
            error_type=type(error).__name__,
            http_status=503,
        )
        raise HTTPException(status_code=503, detail=str(error)) from None

    log_event("search_policy_updated", service="search_settings", status="saved")
    return Response(status_code=204)
