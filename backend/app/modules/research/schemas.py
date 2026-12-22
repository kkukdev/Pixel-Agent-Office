"""웹 검색 설정 HTTP 요청 및 응답 모델"""

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

from app.infrastructure.search.web_search import PROBE_SEARCH_QUERY
from app.modules.providers.provider_settings import RoleId
from app.modules.research.search_settings import (
    DEFAULT_EXTRACT_ENABLED,
    DEFAULT_EXTRACT_MAX_CHARS_PER_URL,
    DEFAULT_EXTRACT_MAX_URLS,
    DEFAULT_EXTRACT_TOTAL_MAX_CHARS,
    DEFAULT_SEARCH_MAX_PIPELINE_SECONDS,
    DEFAULT_SEARCH_MAX_ROUNDS,
    DEFAULT_SEARCH_MAX_TOTAL_QUERIES,
    SearchProviderId,
    WebSearchMode,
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
