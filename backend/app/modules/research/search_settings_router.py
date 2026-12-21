"""검색 설정 HTTP 요청 검증, 응답 및 운영 이벤트 기록"""

from time import monotonic
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

from app.core.operational_log import log_event
from app.infrastructure.search.web_search import WebSearchError
from app.modules.agents.agent_settings import AgentSettingsError
from app.modules.auth.github_auth import require_github_session
from app.modules.research import service
from app.modules.research.schemas import (
    RoleSearchPolicyView as RoleSearchPolicyView,
    SearchKeyUpdate,
    SearchPolicyUpdate,
    SearchProviderView as SearchProviderView,
    SearchSettingsView,
    SearchTestRequest,
    SearchTestResultView,
)
from app.modules.research.search_settings import SEARCH_PROVIDERS, SearchProviderId, SearchSettingsError


search_settings_router = APIRouter(
    prefix="/api/search-settings",
    dependencies=[Depends(require_github_session)],
)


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
        return service.get_search_settings()
    except (SearchSettingsError, AgentSettingsError, WebSearchError) as error:
        raise HTTPException(status_code=503, detail=str(error)) from None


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
        await run_in_threadpool(service.replace_search_provider_key, target_provider, api_key)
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
        service.clear_search_provider_key(target_provider)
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
        result = await run_in_threadpool(service.run_search_probe, target_provider, request.query)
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
        service.save_search_policy(update)
    except service.UnknownSearchPolicyRoleError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    except (AgentSettingsError, SearchSettingsError) as error:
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
