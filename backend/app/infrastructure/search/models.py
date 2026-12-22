"""웹 검색 결과·추출 본문·공급자 오류 모델"""

from dataclasses import dataclass

from app.modules.research.search_settings import SearchProviderId


class WebSearchError(RuntimeError):
    """웹 검색 공급자 설정·인증·통신·응답 오류 예외"""

    def __init__(self, code: str, message: str, *, retryable: bool = False) -> None:
        """오류 분류 코드와 재시도 가능 여부 보관"""
        super().__init__(message)
        self.code = code
        self.retryable = retryable


@dataclass(frozen=True)
class SearchResult:
    """정제·검증을 거친 단일 웹 검색 결과 항목"""

    title: str
    url: str
    snippet: str
    published_date: str | None = None


@dataclass(frozen=True)
class WebSearchResponse:
    """특정 검색 공급자에서 반환한 쿼리별 검색 결과 묶음"""

    provider: SearchProviderId
    query: str
    results: tuple[SearchResult, ...]


@dataclass(frozen=True)
class ExtractedContent:
    """Tavily 본문 추출 및 예산 절단을 거친 단일 URL 본문 항목"""

    url: str
    content: str
    truncated: bool = False
