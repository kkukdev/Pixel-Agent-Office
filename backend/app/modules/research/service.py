"""검색 공급자 키·테스트 및 역할별 검색 정책 유스케이스"""

from app.infrastructure.search.web_search import (
    WebSearchResponse,
    save_search_provider_key,
    search_provider_has_key,
    search_web,
    validate_search_key,
)
from app.modules.agents.agent_settings import load_agent_settings
from app.modules.research.schemas import (
    RoleSearchPolicyView,
    SearchPolicyUpdate,
    SearchProviderView,
    SearchSettingsView,
)
from app.modules.research.search_settings import (
    SEARCH_PROVIDERS,
    SearchProviderId,
    SearchSettings,
    SearchSettingsError,
    load_search_settings,
    save_search_settings,
)


class UnknownSearchPolicyRoleError(SearchSettingsError):
    """오피스에 등록되지 않은 역할에 검색 정책을 지정한 경우의 예외"""


def get_search_settings() -> SearchSettingsView:
    """공급자 키 등록 여부와 역할별 검색 정책·예산 통합 조회"""
    settings = load_search_settings()
    agents = load_agent_settings()
    keys = {
        provider_id: search_provider_has_key(provider_id)
        for provider_id in SEARCH_PROVIDERS
    }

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


def replace_search_provider_key(provider_id: SearchProviderId, api_key: str) -> None:
    """검색 공급자에서 확인한 새 키만 공용 시크릿 파일에 저장"""
    validate_search_key(provider_id, api_key)
    save_search_provider_key(provider_id, api_key)


def clear_search_provider_key(provider_id: SearchProviderId) -> None:
    """공용 시크릿 파일에서 지정한 검색 공급자 키를 빈 값으로 갱신"""
    save_search_provider_key(provider_id, "")


def run_search_probe(provider_id: SearchProviderId, query: str) -> WebSearchResponse:
    """지정 공급자와 저장된 키를 사용해 테스트 검색 결과를 최대 3건 조회"""
    return search_web(query, provider=provider_id, max_results=3)


def save_search_policy(update: SearchPolicyUpdate) -> None:
    """등록 역할의 기본 모드와 검색 예산을 검증해 기존 YAML에 저장"""
    known_role_ids = {role.role_id for role in load_agent_settings().roles}
    if any(role_id not in known_role_ids for role_id in update.role_defaults):
        raise UnknownSearchPolicyRoleError("오피스에 설정된 에이전트 역할만 지정해 주세요.")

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
