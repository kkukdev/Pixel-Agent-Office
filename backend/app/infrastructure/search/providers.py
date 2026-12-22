"""Tavily·Brave HTTP 요청, 공급자 응답 검증 및 검색 결과 변환"""

import httpx2

from app.infrastructure.search.content import sanitize_search_text, sanitize_search_url
from app.infrastructure.search.models import SearchResult, WebSearchError


TAVILY_SEARCH_URL = "https://api.tavily.com/search"
TAVILY_EXTRACT_URL = "https://api.tavily.com/extract"
BRAVE_SEARCH_URL = "https://api.search.brave.com/res/v1/web/search"

MAX_TITLE_LENGTH = 180
MAX_SNIPPET_LENGTH = 500
MAX_PUBLISHED_DATE_LENGTH = 40


def _check_http_response(response: httpx2.Response, *, provider_label: str) -> object:
    """웹 검색 공급자 HTTP 응답 상태 코드 검증 및 JSON 파싱"""
    if response.status_code in {401, 403}:
        raise WebSearchError("authentication", f"{provider_label} API 키 또는 접근 권한을 확인해 주세요.")
    if response.status_code == 429:
        raise WebSearchError(
            "rate_limit",
            f"{provider_label} 검색 요청 한도에 도달했습니다.",
            retryable=True,
        )
    if response.status_code != 200:
        raise WebSearchError(
            "upstream",
            f"{provider_label} 검색 API가 HTTP {response.status_code}를 반환했습니다.",
            retryable=response.status_code in {500, 502, 503, 504},
        )
    try:
        return response.json()
    except ValueError:
        raise WebSearchError("invalid_response", f"{provider_label} 검색 응답 형식을 확인할 수 없습니다.") from None


def search_tavily(
    query: str,
    *,
    api_key: str,
    max_results: int,
    timeout_seconds: float,
) -> tuple[SearchResult, ...]:
    """Tavily Search API 호출 및 정제된 결과 튜플 반환"""
    try:
        response = httpx2.post(
            TAVILY_SEARCH_URL,
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
            json={
                "query": query,
                "search_depth": "basic",
                "max_results": max_results,
                "include_answer": False,
                "include_raw_content": False,
            },
            timeout=timeout_seconds,
        )
    except httpx2.TimeoutException:
        raise WebSearchError("timeout", "Tavily 검색 응답 시간이 초과됐습니다.", retryable=True) from None
    except httpx2.RequestError:
        raise WebSearchError("connection", "Tavily 검색 API에 연결할 수 없습니다.", retryable=True) from None

    payload = _check_http_response(response, provider_label="Tavily")
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise WebSearchError("invalid_response", "Tavily 검색 결과 목록을 확인할 수 없습니다.")

    items: list[SearchResult] = []
    for entry in payload["results"]:
        if not isinstance(entry, dict):
            continue
        safe_url = sanitize_search_url(entry.get("url"))
        if safe_url is None:
            continue
        title = sanitize_search_text(entry.get("title"), max_length=MAX_TITLE_LENGTH) or safe_url
        snippet = sanitize_search_text(entry.get("content"), max_length=MAX_SNIPPET_LENGTH)
        published_date = sanitize_search_text(
            entry.get("published_date"), max_length=MAX_PUBLISHED_DATE_LENGTH
        ) or None
        items.append(SearchResult(title=title, url=safe_url, snippet=snippet, published_date=published_date))
        if len(items) >= max_results:
            break
    return tuple(items)


def search_brave(
    query: str,
    *,
    api_key: str,
    max_results: int,
    timeout_seconds: float,
) -> tuple[SearchResult, ...]:
    """Brave Search API 호출 및 정제된 결과 튜플 반환"""
    try:
        response = httpx2.get(
            BRAVE_SEARCH_URL,
            headers={
                "Accept": "application/json",
                "X-Subscription-Token": api_key,
            },
            params={
                "q": query,
                "count": max_results,
            },
            timeout=timeout_seconds,
        )
    except httpx2.TimeoutException:
        raise WebSearchError("timeout", "Brave Search 응답 시간이 초과됐습니다.", retryable=True) from None
    except httpx2.RequestError:
        raise WebSearchError("connection", "Brave Search API에 연결할 수 없습니다.", retryable=True) from None

    payload = _check_http_response(response, provider_label="Brave Search")
    if not isinstance(payload, dict):
        raise WebSearchError("invalid_response", "Brave Search 응답 형식을 확인할 수 없습니다.")
    web_section = payload.get("web")
    raw_results = web_section.get("results") if isinstance(web_section, dict) else []
    if not isinstance(raw_results, list):
        raise WebSearchError("invalid_response", "Brave Search 결과 목록을 확인할 수 없습니다.")

    items: list[SearchResult] = []
    for entry in raw_results:
        if not isinstance(entry, dict):
            continue
        safe_url = sanitize_search_url(entry.get("url"))
        if safe_url is None:
            continue
        title = sanitize_search_text(entry.get("title"), max_length=MAX_TITLE_LENGTH) or safe_url
        snippet = sanitize_search_text(entry.get("description"), max_length=MAX_SNIPPET_LENGTH)
        published_date = sanitize_search_text(
            entry.get("page_age") or entry.get("age"),
            max_length=MAX_PUBLISHED_DATE_LENGTH,
        ) or None
        items.append(SearchResult(title=title, url=safe_url, snippet=snippet, published_date=published_date))
        if len(items) >= max_results:
            break
    return tuple(items)


def request_tavily_extract(
    target_urls: list[str],
    *,
    api_key: str,
    timeout_seconds: float,
) -> list[object]:
    """Tavily 본문 추출 HTTP 요청 및 응답의 원본 결과 목록 반환"""
    try:
        response = httpx2.post(
            TAVILY_EXTRACT_URL,
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
            json={"urls": target_urls},
            timeout=timeout_seconds,
        )
    except httpx2.TimeoutException:
        raise WebSearchError("timeout", "Tavily 본문 추출 응답 시간이 초과됐습니다.", retryable=True) from None
    except httpx2.RequestError:
        raise WebSearchError("connection", "Tavily 본문 추출 API에 연결할 수 없습니다.", retryable=True) from None

    payload = _check_http_response(response, provider_label="Tavily")
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise WebSearchError("invalid_response", "Tavily 본문 추출 결과 목록을 확인할 수 없습니다.")
    return payload["results"]


def normalize_tavily_extract_results(results: list[object]) -> dict[str, object]:
    """중복·유효하지 않은 URL을 제외하고 URL별 원본 본문 필드 선택"""
    raw_by_url: dict[str, object] = {}
    for entry in results:
        if not isinstance(entry, dict):
            continue
        safe_url = sanitize_search_url(entry.get("url"))
        if safe_url is None or safe_url in raw_by_url:
            continue
        raw_body = entry.get("raw_content")
        if not isinstance(raw_body, str) or not raw_body.strip():
            raw_body = entry.get("content")
        raw_by_url[safe_url] = raw_body
    return raw_by_url
