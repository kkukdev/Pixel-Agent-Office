"""웹 검색 공급자 우선순위 및 역할별 기본 검색 정책 설정 로드·원자적 저장 모듈"""

from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from app.core.paths import PROJECT_ROOT
from app.modules.providers.provider_settings import RoleId
from app.modules.research.search_trace import WebSearchMode as WebSearchMode


SEARCH_SETTINGS_PATH = PROJECT_ROOT / "config" / "search.yaml"
SearchProviderId = Literal["tavily", "brave"]

DEFAULT_SEARCH_PROVIDER_ORDER: tuple[SearchProviderId, ...] = ("tavily", "brave")
DEFAULT_SEARCH_MAX_RESULTS = 5
DEFAULT_SEARCH_TIMEOUT_SECONDS = 10
DEFAULT_EXTRACT_ENABLED = True
DEFAULT_EXTRACT_MAX_URLS = 3
DEFAULT_EXTRACT_MAX_CHARS_PER_URL = 3000
DEFAULT_EXTRACT_TOTAL_MAX_CHARS = 10000
DEFAULT_SEARCH_MAX_ROUNDS = 2
DEFAULT_SEARCH_MAX_TOTAL_QUERIES = 6
DEFAULT_SEARCH_MAX_PIPELINE_SECONDS = 90
DEFAULT_ROLE_SEARCH_MODES: dict[str, WebSearchMode] = {
    "researcher": "on",
    "developer": "auto",
    "planner": "auto",
    "qa": "auto",
    "editor": "auto",
    "pm": "off",
}

_write_lock = Lock()


@dataclass(frozen=True)
class SearchProviderSpec:
    """지원 웹 검색 공급자 표시 이름 및 API 키 환경변수 정의"""

    provider_id: SearchProviderId
    label: str
    api_key_env: str


SEARCH_PROVIDERS: dict[SearchProviderId, SearchProviderSpec] = {
    "tavily": SearchProviderSpec(
        provider_id="tavily",
        label="Tavily",
        api_key_env="TAVILY_API_KEY",
    ),
    "brave": SearchProviderSpec(
        provider_id="brave",
        label="Brave Search",
        api_key_env="BRAVE_SEARCH_API_KEY",
    ),
}


class SearchSettingsError(ValueError):
    """웹 검색 설정 파일 읽기·검증·저장 실패 예외"""


class SearchSettings(BaseModel):
    """웹 검색 공급자 우선순위, 결과 한도 및 역할별 기본 검색 모드 설정 모델"""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    provider_order: tuple[SearchProviderId, ...] = Field(
        default=DEFAULT_SEARCH_PROVIDER_ORDER,
        min_length=1,
    )
    max_results: int = Field(default=DEFAULT_SEARCH_MAX_RESULTS, ge=1, le=10)
    timeout_seconds: int = Field(default=DEFAULT_SEARCH_TIMEOUT_SECONDS, ge=3, le=30)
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
    role_defaults: dict[RoleId, WebSearchMode] = Field(
        default_factory=lambda: dict(DEFAULT_ROLE_SEARCH_MODES)
    )

    @field_validator("provider_order", mode="before")
    @classmethod
    def coerce_provider_order(cls, value: object) -> object:
        """YAML 목록을 튜플로 변환해 엄격 검증 모델과 호환"""
        if isinstance(value, list):
            return tuple(value)
        return value

    @field_validator("provider_order")
    @classmethod
    def unique_providers(cls, value: tuple[SearchProviderId, ...]) -> tuple[SearchProviderId, ...]:
        """중복된 검색 공급자 지정 차단"""
        if len(set(value)) != len(value):
            raise ValueError("검색 공급자 우선순위에 중복 항목을 넣을 수 없습니다.")
        return value

    @model_validator(mode="after")
    def validate_extract_budget(self) -> "SearchSettings":
        """본문 추출 예산 및 다회전 총 쿼리 상한 교차 검증"""
        if self.extract_total_max_chars < self.extract_max_chars_per_url:
            raise ValueError("전체 본문 추출 최대 문자 수는 URL당 최대 문자 수 이상이어야 합니다.")
        if self.max_total_queries < self.max_rounds:
            raise ValueError("총 검색 쿼리 상한은 최대 재검색 회전 수 이상이어야 합니다.")
        return self

    def mode_for_role(self, role_id: str) -> WebSearchMode:
        """지정 역할에 적용할 기본 웹 검색 모드 반환

        Args:
            role_id: 조회할 에이전트 역할 ID

        Returns:
            역할별 설정값 또는 기본 모드(`researcher`는 `on`, `pm`은 `off`, 그 외 `auto`)
        """
        if role_id in self.role_defaults:
            return self.role_defaults[role_id]
        return DEFAULT_ROLE_SEARCH_MODES.get(role_id, "auto")


def load_search_settings(path: Path | None = None) -> SearchSettings:
    """웹 검색 YAML 설정 로드 및 파일 미존재 시 기본 설정 반환

    Args:
        path: 대체 설정 파일 경로(미지정 시 `config/search.yaml`)

    Returns:
        검증된 `SearchSettings` 객체

    Raises:
        SearchSettingsError: 파일 읽기, YAML 파싱 또는 스키마 검증 실패 시 발생
    """
    target_path = SEARCH_SETTINGS_PATH if path is None else path
    try:
        with target_path.open(encoding="utf-8") as config_file:
            data = YAML(typ="safe", pure=True).load(config_file)
    except FileNotFoundError:
        return SearchSettings()
    except (OSError, UnicodeError, YAMLError):
        raise SearchSettingsError("config/search.yaml을 읽을 수 없습니다.") from None

    if data is None:
        return SearchSettings()

    try:
        return SearchSettings.model_validate(data)
    except ValidationError:
        raise SearchSettingsError(
            "config/search.yaml의 검색 공급자 순서와 역할별 기본 설정을 확인해 주세요."
        ) from None


def save_search_settings(
    settings: SearchSettings,
    path: Path | None = None,
) -> None:
    """웹 검색 설정 검증 및 임시 파일 원자적 교체 저장

    Args:
        settings: 저장할 `SearchSettings` 객체
        path: 대체 설정 파일 경로(미지정 시 `config/search.yaml`)

    Raises:
        SearchSettingsError: 검증 실패 또는 파일 쓰기 오류 시 발생
    """
    target_path = SEARCH_SETTINGS_PATH if path is None else path
    try:
        validated = SearchSettings.model_validate(settings.model_dump(mode="python"))
    except ValidationError:
        raise SearchSettingsError(
            "config/search.yaml의 검색 공급자 순서와 역할별 기본 설정을 확인해 주세요."
        ) from None

    with _write_lock:
        temporary_path: Path | None = None
        try:
            target_path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=target_path.parent,
                delete=False,
            ) as temporary:
                temporary_path = Path(temporary.name)
                YAML(typ="safe", pure=True).dump(validated.model_dump(mode="json"), temporary)
            temporary_path.replace(target_path)
        except (OSError, YAMLError):
            raise SearchSettingsError("웹 검색 설정을 저장할 수 없습니다.") from None
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
