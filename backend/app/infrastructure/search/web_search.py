"""웹 검색 공급자 키·폴백·본문 추출 예산 및 호환 호출 진입점"""

from collections.abc import Sequence
from contextlib import nullcontext

from app.core.operational_log import log_event, trace_external_request
from app.infrastructure.llm.llm import LLMProviderError
from app.infrastructure.llm.provider_secrets import read_provider_key, save_provider_key
from app.infrastructure.search.content import (
    MAX_QUERY_LENGTH as MAX_QUERY_LENGTH,
    MAX_URL_LENGTH as MAX_URL_LENGTH,
    MIN_EXTRACT_PARTIAL_CHARS as MIN_EXTRACT_PARTIAL_CHARS,
    sanitize_search_text,
    sanitize_search_url,
    trim_extracted_content,
)
from app.infrastructure.search.formatting import (
    format_search_results_for_prompt as format_search_results_for_prompt,
    format_search_sources_markdown as format_search_sources_markdown,
)
from app.infrastructure.search.models import (
    ExtractedContent,
    SearchResult as SearchResult,
    WebSearchError,
    WebSearchResponse,
)
from app.infrastructure.search.providers import (
    BRAVE_SEARCH_URL as BRAVE_SEARCH_URL,
    MAX_PUBLISHED_DATE_LENGTH as MAX_PUBLISHED_DATE_LENGTH,
    MAX_SNIPPET_LENGTH as MAX_SNIPPET_LENGTH,
    MAX_TITLE_LENGTH as MAX_TITLE_LENGTH,
    TAVILY_EXTRACT_URL as TAVILY_EXTRACT_URL,
    TAVILY_SEARCH_URL as TAVILY_SEARCH_URL,
    normalize_tavily_extract_results,
    request_tavily_extract,
    search_brave,
    search_tavily,
)
from app.modules.research.search_settings import (
    SEARCH_PROVIDERS,
    SearchProviderId,
    SearchSettings,
    load_search_settings,
)


PROBE_SEARCH_QUERY = "Python programming language"


def _normalize_query(query: str) -> str:
    """검색 쿼리 공백 정리 및 길이 검증"""
    normalized = sanitize_search_text(query, max_length=MAX_QUERY_LENGTH)
    if not normalized:
        raise WebSearchError("invalid_query", "검색할 쿼리를 입력해 주세요.")
    return normalized


def read_search_provider_key(provider_id: SearchProviderId) -> str:
    """지정 웹 검색 공급자의 저장된 API 키 조회

    Args:
        provider_id: 검색 공급자 ID(`tavily` 또는 `brave`)

    Returns:
        저장된 API 키 문자열(미설정 시 빈 문자열)

    Raises:
        WebSearchError: 시크릿 파일 읽기 실패 시 발생
    """
    spec = SEARCH_PROVIDERS[provider_id]
    try:
        return read_provider_key(spec.api_key_env)
    except LLMProviderError as error:
        raise WebSearchError("configuration", str(error)) from None


def save_search_provider_key(provider_id: SearchProviderId, api_key: str) -> None:
    """지정 웹 검색 공급자의 API 키를 `secrets/providers.env`에 저장 또는 삭제

    Args:
        provider_id: 검색 공급자 ID(`tavily` 또는 `brave`)
        api_key: 저장할 API 키(삭제 시 빈 문자열)

    Raises:
        WebSearchError: 시크릿 파일 저장 실패 시 발생
    """
    spec = SEARCH_PROVIDERS[provider_id]
    try:
        save_provider_key(spec.api_key_env, api_key)
    except LLMProviderError as error:
        raise WebSearchError("configuration", str(error)) from None


def search_provider_has_key(provider_id: SearchProviderId) -> bool:
    """지정 웹 검색 공급자의 API 키 설정 여부 반환"""
    return bool(read_search_provider_key(provider_id))


def has_any_search_provider_key(settings: SearchSettings | None = None) -> bool:
    """설정된 검색 공급자 중 API 키가 1개 이상 등록되어 있는지 확인"""
    resolved = load_search_settings() if settings is None else settings
    return any(search_provider_has_key(provider_id) for provider_id in resolved.provider_order)


def _execute_provider_search(
    provider_id: SearchProviderId,
    query: str,
    *,
    api_key: str,
    max_results: int,
    timeout_seconds: float,
    task_id: str | None = None,
) -> WebSearchResponse:
    """단일 웹 검색 공급자 실행 및 작업 연동 외부 요청 추적"""
    trace_ctx = (
        trace_external_request(task_id, f"web_search:{provider_id}", "web_search", provider=provider_id)
        if task_id is not None
        else nullcontext()
    )
    with trace_ctx:
        if provider_id == "tavily":
            results = search_tavily(
                query,
                api_key=api_key,
                max_results=max_results,
                timeout_seconds=timeout_seconds,
            )
        else:
            results = search_brave(
                query,
                api_key=api_key,
                max_results=max_results,
                timeout_seconds=timeout_seconds,
            )
    return WebSearchResponse(provider=provider_id, query=query, results=results)


def validate_search_key(
    provider_id: SearchProviderId,
    api_key: str,
    *,
    timeout_seconds: float = 10.0,
) -> None:
    """저장 전 웹 검색 공급자 API 키의 인증 유효성 확인

    Args:
        provider_id: 검증할 검색 공급자 ID(`tavily` 또는 `brave`)
        api_key: 검증할 API 키 원문
        timeout_seconds: 검증 요청 제한 시간(초)

    Raises:
        WebSearchError: 키 누락·인증 실패·한도 초과·네트워크 오류 시 발생
    """
    cleaned_key = api_key.strip()
    if not cleaned_key:
        raise WebSearchError("authentication", "검색 API 키를 입력해 주세요.")
    _execute_provider_search(
        provider_id,
        PROBE_SEARCH_QUERY,
        api_key=cleaned_key,
        max_results=1,
        timeout_seconds=timeout_seconds,
    )


def search_web(
    query: str,
    *,
    provider: SearchProviderId | None = None,
    settings: SearchSettings | None = None,
    max_results: int | None = None,
    timeout_seconds: float | None = None,
    task_id: str | None = None,
) -> WebSearchResponse:
    """설정된 검색 공급자 우선순위에 따라 웹 검색 실행 및 실패 시 다음 공급자 자동 폴백

    Args:
        query: 실행할 검색 쿼리 문자열
        provider: 특정 공급자 강제 지정(미지정 시 `settings.provider_order` 순서 적용)
        settings: 적용할 `SearchSettings`(미지정 시 `config/search.yaml` 로드)
        max_results: 결과 수 재정의(미지정 시 설정값 사용)
        timeout_seconds: 제한 시간 재정의(미지정 시 설정값 사용)
        task_id: 운영 로그 외부 요청 추적에 연결할 작업 ID(선택)

    Returns:
        정제된 검색 결과를 담은 `WebSearchResponse`

    Raises:
        WebSearchError: 쿼리 형식 오류, 키 미설정 또는 모든 후보 공급자 실패 시 발생
    """
    normalized_query = _normalize_query(query)
    resolved_settings = load_search_settings() if settings is None else settings
    resolved_max_results = resolved_settings.max_results if max_results is None else max_results
    resolved_timeout = float(
        resolved_settings.timeout_seconds if timeout_seconds is None else timeout_seconds
    )

    if provider is not None:
        api_key = read_search_provider_key(provider)
        if not api_key:
            spec = SEARCH_PROVIDERS[provider]
            raise WebSearchError("configuration", f"{spec.api_key_env}를 설정해 주세요.")
        return _execute_provider_search(
            provider,
            normalized_query,
            api_key=api_key,
            max_results=resolved_max_results,
            timeout_seconds=resolved_timeout,
            task_id=task_id,
        )

    candidates: list[tuple[SearchProviderId, str]] = []
    for provider_id in resolved_settings.provider_order:
        api_key = read_search_provider_key(provider_id)
        if api_key:
            candidates.append((provider_id, api_key))

    if not candidates:
        raise WebSearchError("configuration", "등록된 웹 검색 API 키가 없습니다.")

    last_error: WebSearchError | None = None
    for index, (provider_id, api_key) in enumerate(candidates):
        try:
            return _execute_provider_search(
                provider_id,
                normalized_query,
                api_key=api_key,
                max_results=resolved_max_results,
                timeout_seconds=resolved_timeout,
                task_id=task_id,
            )
        except WebSearchError as error:
            last_error = error
            if index + 1 < len(candidates):
                next_provider = candidates[index + 1][0]
                log_event(
                    "web_search_fallback_switched",
                    task_id=task_id,
                    provider=next_provider,
                    service=f"web_search:{provider_id}",
                    error_code=error.code,
                    status="switched",
                )
                continue
            raise

    assert last_error is not None
    raise last_error


def extract_web_contents(
    urls: Sequence[str],
    *,
    settings: SearchSettings | None = None,
    focus_terms: Sequence[str] = (),
    max_urls: int | None = None,
    max_chars_per_url: int | None = None,
    total_max_chars: int | None = None,
    timeout_seconds: float | None = None,
    task_id: str | None = None,
) -> dict[str, ExtractedContent]:
    """Tavily `/extract` API로 지정 URL 본문을 일괄 추출하고 URL별·총량 예산 내로 정제

    Args:
        urls: 본문을 추출할 우선순위 정렬 URL 목록
        settings: 적용할 `SearchSettings`(미지정 시 `config/search.yaml` 로드)
        focus_terms: 긴 본문 절단 시 우선 보존할 검색 쿼리·주제어 목록
        max_urls: 추출 대상 최대 URL 수 재정의
        max_chars_per_url: URL 1건당 최대 본문 문자 수 재정의
        total_max_chars: 전체 추출 본문 합산 최대 문자 수 재정의
        timeout_seconds: 요청 제한 시간(초) 재정의
        task_id: 운영 로그 외부 요청 추적에 연결할 작업 ID(선택)

    Returns:
        정제된 URL을 키로 하는 `ExtractedContent` 사전

    Raises:
        WebSearchError: Tavily API 키 미설정, 인증 실패, 한도 초과, 타임아웃 또는 통신 오류 시 발생
    """
    resolved_settings = load_search_settings() if settings is None else settings
    resolved_max_urls = resolved_settings.extract_max_urls if max_urls is None else max_urls
    resolved_per_url = (
        resolved_settings.extract_max_chars_per_url
        if max_chars_per_url is None
        else max_chars_per_url
    )
    resolved_total = (
        resolved_settings.extract_total_max_chars
        if total_max_chars is None
        else total_max_chars
    )
    resolved_timeout = float(
        resolved_settings.timeout_seconds if timeout_seconds is None else timeout_seconds
    )

    target_urls: list[str] = []
    seen_urls: set[str] = set()
    for raw_url in urls:
        safe_url = sanitize_search_url(raw_url)
        if safe_url is None or safe_url in seen_urls:
            continue
        seen_urls.add(safe_url)
        target_urls.append(safe_url)
        if len(target_urls) >= resolved_max_urls:
            break

    if not target_urls or resolved_per_url <= 0 or resolved_total <= 0:
        return {}

    api_key = read_search_provider_key("tavily")
    if not api_key:
        spec = SEARCH_PROVIDERS["tavily"]
        raise WebSearchError("configuration", f"{spec.api_key_env}를 설정해 주세요.")

    trace_ctx = (
        trace_external_request(task_id, "web_search:tavily", "web_extract", provider="tavily")
        if task_id is not None
        else nullcontext()
    )
    with trace_ctx:
        raw_results = request_tavily_extract(
            target_urls,
            api_key=api_key,
            timeout_seconds=resolved_timeout,
        )

    # 외부 요청 추적 종료 후 결과 정제와 본문 예산 적용
    raw_by_url = normalize_tavily_extract_results(raw_results)

    extracted: dict[str, ExtractedContent] = {}
    remaining_total = resolved_total
    for target_url in target_urls:
        if remaining_total <= 0:
            break
        raw_body = raw_by_url.get(target_url)
        if raw_body is None:
            continue
        url_budget = min(resolved_per_url, remaining_total)
        trimmed, truncated = trim_extracted_content(
            raw_body,
            max_chars=url_budget,
            focus_terms=focus_terms,
        )
        if not trimmed:
            continue
        extracted[target_url] = ExtractedContent(
            url=target_url,
            content=trimmed,
            truncated=truncated,
        )
        remaining_total -= len(trimmed)

    return extracted
