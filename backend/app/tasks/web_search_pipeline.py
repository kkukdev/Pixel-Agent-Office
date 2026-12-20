"""모든 LLM 공급자 공용 2단계 웹 검색 파이프라인(쿼리 판단·생성 → 검색 실행 → 참고 자료·출처 결합) 모듈"""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from app.integrations.llm import ChatMessage
from app.integrations.llm_providers import (
    complete_model_text,
    resolve_llm_timeout_seconds,
    resolve_model_max_tokens,
)
from app.integrations.web_search import (
    MAX_QUERY_LENGTH,
    ExtractedContent,
    WebSearchError,
    WebSearchResponse,
    extract_web_contents,
    format_search_results_for_prompt,
    format_search_sources_markdown,
    has_any_search_provider_key,
    sanitize_search_text,
    search_provider_has_key,
    search_web,
)
from app.operational_log import log_event, trace_external_request
from app.provider_settings import ModelReference
from app.search_settings import SearchSettings, WebSearchMode, load_search_settings
from app.tasks.model_execution import TaskModelRunner
from app.tasks.task_leases import TASK_LEASE_SECONDS, extend_task_lease
from app.tasks.tool_permissions import (
    PermissionMode,
    require_review_tool_permission,
    require_web_search_permission,
)


MAX_PIPELINE_QUERIES = 3
SEARCH_PLAN_DEFAULT_MAX_TOKENS = 1024
SEARCH_PLAN_TIMEOUT_SECONDS = 90.0
SEARCH_LEASE_BUFFER_SECONDS = 120
REVIEW_PLAN_CONTEXT_MAX_CHARS = 6000
PREREQUISITE_PLAN_MAX_CHARS = 1500
COMMAND_FALLBACK_QUERY_MAX_CHARS = 200

WebSearchPipelineStatus = Literal["disabled", "skipped_no_key", "not_needed", "searched", "failed"]
SearchContextKind = Literal["command", "review"]


@dataclass(frozen=True)
class WebSearchPipelineResult:
    """2단계 웹 검색 파이프라인 실행 결과 및 프롬프트·출처 산출물"""

    effective_mode: WebSearchMode
    status: WebSearchPipelineStatus
    queries: tuple[str, ...] = ()
    responses: tuple[WebSearchResponse, ...] = ()
    extracted_count: int = 0
    prompt_block: str = ""
    sources_markdown: str = ""


def _select_top_extract_urls(
    responses: Sequence[WebSearchResponse],
    *,
    max_urls: int,
) -> list[str]:
    """다중 쿼리 검색 결과에서 순위 교차(rank-interleaved) 방식으로 상위 고유 URL 선별"""
    if max_urls <= 0:
        return []
    max_depth = max((len(response.results) for response in responses), default=0)
    selected: list[str] = []
    seen: set[str] = set()
    for rank in range(max_depth):
        for response in responses:
            if rank >= len(response.results):
                continue
            url = response.results[rank].url
            if url in seen:
                continue
            seen.add(url)
            selected.append(url)
            if len(selected) >= max_urls:
                return selected
    return selected


def resolve_effective_web_search_mode(
    requested_mode: WebSearchMode | None,
    *,
    role_id: str,
    settings: SearchSettings | None = None,
) -> WebSearchMode:
    """작업별 명시 모드와 역할 기본 정책을 결합해 최종 웹 검색 모드 결정"""
    if requested_mode is not None:
        return requested_mode
    resolved = load_search_settings() if settings is None else settings
    return resolved.mode_for_role(role_id)


def _strip_json_wrapper(raw_response: str) -> str:
    """마크다운 코드 펜스 또는 앞뒤 설명 문구가 섞인 LLM 응답에서 JSON 객체 추출"""
    stripped = raw_response.strip()
    opening, _, contents = stripped.partition("\n")
    if opening.lower().strip() in {"```json", "```"} and contents.rstrip().endswith("```"):
        stripped = contents.rstrip().removesuffix("```").strip()
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start != -1 and end != -1 and end > start:
        return stripped[start : end + 1]
    return stripped


def _parse_search_plan(raw_response: str) -> tuple[bool, tuple[str, ...]]:
    """LLM 검색 계획 JSON 응답을 `(검색 필요 여부, 정제된 쿼리 목록)`으로 파싱"""
    try:
        payload = json.loads(_strip_json_wrapper(raw_response))
    except ValueError:
        return False, ()
    if not isinstance(payload, dict):
        return False, ()

    raw_should_search = payload.get("should_search")
    should_search = raw_should_search if isinstance(raw_should_search, bool) else False
    raw_queries = payload.get("queries")
    if not isinstance(raw_queries, list):
        return should_search, ()

    deduped: list[str] = []
    seen_lower: set[str] = set()
    for candidate in raw_queries:
        if not isinstance(candidate, str):
            continue
        cleaned = sanitize_search_text(candidate, max_length=MAX_QUERY_LENGTH)
        if not cleaned:
            continue
        lowered = cleaned.lower()
        if lowered in seen_lower:
            continue
        seen_lower.add(lowered)
        deduped.append(cleaned)
        if len(deduped) >= MAX_PIPELINE_QUERIES:
            break

    return should_search, tuple(deduped)


def _build_search_plan_messages(
    *,
    role_label: str,
    effective_mode: WebSearchMode,
    context_kind: SearchContextKind,
    context_text: str,
    prerequisites: Sequence[str],
) -> list[ChatMessage]:
    """1단계 웹 검색 필요 여부 판단 및 검색어 생성용 프롬프트 메시지 구성"""
    if context_kind == "review":
        mode_guidance = (
            "PR 변경 내용에서 검증이 필요한 공개 라이브러리·프레임워크·API 스펙·보안 권고(CVE)에 대한 "
            "핵심 웹 검색어 1~3개를 작성해 {\"should_search\": true, \"queries\": [\"...\"]} 형식으로 답하세요."
            if effective_mode == "on"
            else "PR 변경 내용을 검토할 때 최신 라이브러리 버전·공식 API 변경·보안 취약점 확인이 실제로 "
            "필요한 경우에만 {\"should_search\": true, \"queries\": [\"...\"]}(1~3개)로 답하고, "
            "diff 자체만으로 충분히 검토할 수 있으면 {\"should_search\": false, \"queries\": []}로 답하세요."
        )
        system_prompt = (
            f"당신은 {role_label} 코드 리뷰어의 웹 검색 계획기입니다. "
            f"{mode_guidance} "
            "검색어에는 사내 코드 원문, 저장소 이름, 내부 경로, 자격 증명, 개인정보를 절대 넣지 말고 "
            "공개 기술·패키지·API·표준 키워드만 작성하세요. "
            "설명 없이 JSON 객체 하나만 출력하세요."
        )
        user_content = context_text[:REVIEW_PLAN_CONTEXT_MAX_CHARS]
        return [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ]

    mode_guidance = (
        "요청에 답하는 데 도움이 되는 최신 정보·공식 문서·버전·동향 확인용 핵심 웹 검색어 1~3개를 작성해 "
        "{\"should_search\": true, \"queries\": [\"...\"]} 형식으로 답하세요."
        if effective_mode == "on"
        else "요청에 답하기 위해 최신 정보·공식 문서·버전·외부 동향·사실 확인이 필요하면 "
        "{\"should_search\": true, \"queries\": [\"...\"]}(1~3개)로 답하고, "
        "제공된 자료와 일반 지식만으로 충분하면 {\"should_search\": false, \"queries\": []}로 답하세요."
    )
    system_prompt = (
        f"당신은 {role_label} 역할의 웹 검색 계획기입니다. "
        f"{mode_guidance} "
        "검색어에는 API 키, 토큰, 비밀번호, 개인정보, 내부 기밀을 절대 포함하지 말고 "
        "공개 사실·기술 조회용 간결한 키워드만 작성하세요. "
        "설명 없이 JSON 객체 하나만 출력하세요."
    )
    payload: dict[str, object] = {"instruction": context_text}
    if prerequisites:
        joined_prereq = "\n\n".join(prerequisites)[:PREREQUISITE_PLAN_MAX_CHARS]
        payload["prerequisite_excerpt"] = joined_prereq
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]


def append_search_sources_markdown(content: str, sources_markdown: str) -> str:
    """검증된 참고 출처 마크다운 블록을 중복 없이 최종 응답 하단에 첨부"""
    if not sources_markdown:
        return content
    if "## 참고 출처" in content:
        return content
    return f"{content.rstrip()}\n\n{sources_markdown}"


def run_web_search_pipeline(
    *,
    task_id: str,
    lease_token: str,
    role_id: str,
    role_label: str,
    permission_mode: PermissionMode,
    requested_mode: WebSearchMode | None,
    model_runner: TaskModelRunner,
    context_kind: SearchContextKind,
    context_text: str,
    prerequisites: Sequence[str] = (),
    target_repo_id: int | None = None,
    requested_repo_id: int | None = None,
    settings: SearchSettings | None = None,
) -> WebSearchPipelineResult:
    """모델 독립적 2단계 웹 검색 파이프라인 실행(1단계 쿼리 계획 → 2단계 검색 및 정제)

    Args:
        task_id: 현재 실행 중인 작업 ID
        lease_token: 임대 연장 검증용 실행 임대 토큰
        role_id: 실행 역할 ID
        role_label: 실행 역할 표시 이름
        permission_mode: 작업 권한 모드(`A`/`B`/`C`)
        requested_mode: 작업별 명시 웹 검색 모드(`None`이면 역할 기본 정책 적용)
        model_runner: 모델 폴백 전환을 담당하는 `TaskModelRunner`
        context_kind: 명령(`command`) 또는 PR 리뷰(`review`) 컨텍스트 구분
        context_text: 사용자 지시문 또는 PR diff 요약 텍스트
        prerequisites: PM 하위 작업 선행 결과 목록
        target_repo_id: 리뷰 작업의 허용 대상 저장소 ID(리뷰 전용)
        requested_repo_id: 리뷰 요청 저장소 ID(리뷰 전용)
        settings: 대체 `SearchSettings`(미지정 시 `config/search.yaml` 로드)

    Returns:
        최종 검색 상태·프롬프트 주입 블록·출처 마크다운을 담은 `WebSearchPipelineResult`
    """
    resolved_settings = load_search_settings() if settings is None else settings
    effective_mode = resolve_effective_web_search_mode(
        requested_mode, role_id=role_id, settings=resolved_settings
    )
    if effective_mode == "off":
        return WebSearchPipelineResult(effective_mode="off", status="disabled")

    # 리뷰와 일반 명령 모두 web.search 도구 권한 정책을 공통 적용
    if context_kind == "review" and target_repo_id is not None and requested_repo_id is not None:
        require_review_tool_permission(
            "web.search",
            permission_mode=permission_mode,
            target_repo_id=target_repo_id,
            requested_repo_id=requested_repo_id,
        )
    else:
        require_web_search_permission(permission_mode)

    # 검색 API 키가 전혀 없으면 쿼리 계획 LLM 호출 없이 안전 폴백
    if not has_any_search_provider_key(resolved_settings):
        log_event(
            "web_search_skipped",
            task_id=task_id,
            role_id=role_id,
            status="skipped_no_key",
            error_code="configuration",
        )
        return WebSearchPipelineResult(effective_mode=effective_mode, status="skipped_no_key")

    plan_messages = _build_search_plan_messages(
        role_label=role_label,
        effective_mode=effective_mode,
        context_kind=context_kind,
        context_text=context_text,
        prerequisites=prerequisites,
    )

    def _plan_queries(selected: ModelReference) -> str:
        """선택된 모델로 검색 필요 여부와 1~3개 쿼리 JSON 생성"""
        timeout_seconds = resolve_llm_timeout_seconds(
            selected.provider, default=SEARCH_PLAN_TIMEOUT_SECONDS
        )
        max_tokens = resolve_model_max_tokens(
            selected.provider, selected.max_tokens, default=SEARCH_PLAN_DEFAULT_MAX_TOKENS
        )
        if timeout_seconds >= TASK_LEASE_SECONDS:
            extend_task_lease(
                task_id,
                lease_token=lease_token,
                minimum_seconds=int(timeout_seconds) + SEARCH_LEASE_BUFFER_SECONDS,
            )
        with trace_external_request(
            task_id,
            selected.provider,
            "plan_web_search",
            provider=selected.provider,
            model_id=selected.model_id,
        ):
            return complete_model_text(
                selected.provider,
                selected.model_id,
                plan_messages,
                max_tokens=max_tokens,
                direct=True,
                timeout_seconds=timeout_seconds,
                task_id=task_id,
            )

    raw_plan = model_runner.run(_plan_queries)
    should_search, queries = _parse_search_plan(raw_plan)

    if effective_mode == "auto" and (not should_search or not queries):
        log_event("web_search_skipped", task_id=task_id, role_id=role_id, status="not_needed")
        return WebSearchPipelineResult(effective_mode=effective_mode, status="not_needed")

    if effective_mode == "on" and not queries:
        if context_kind == "command":
            fallback_query = sanitize_search_text(
                context_text, max_length=COMMAND_FALLBACK_QUERY_MAX_CHARS
            )
            queries = (fallback_query,) if fallback_query else ()
        if not queries:
            log_event("web_search_skipped", task_id=task_id, role_id=role_id, status="not_needed")
            return WebSearchPipelineResult(effective_mode=effective_mode, status="not_needed")

    responses: list[WebSearchResponse] = []
    for query in queries:
        try:
            response = search_web(query, settings=resolved_settings, task_id=task_id)
        except WebSearchError as error:
            log_event(
                "web_search_failed",
                task_id=task_id,
                role_id=role_id,
                error_code=error.code,
                status="failed",
            )
            if error.code == "configuration":
                break
            continue
        if response.results:
            responses.append(response)

    extracted_by_url: dict[str, ExtractedContent] = {}
    if (
        responses
        and resolved_settings.extract_enabled
        and search_provider_has_key("tavily")
    ):
        candidate_urls = _select_top_extract_urls(
            responses,
            max_urls=resolved_settings.extract_max_urls,
        )
        if candidate_urls:
            try:
                extracted_by_url = extract_web_contents(
                    candidate_urls,
                    settings=resolved_settings,
                    focus_terms=queries,
                    task_id=task_id,
                )
            except WebSearchError as error:
                log_event(
                    "web_extract_failed",
                    task_id=task_id,
                    role_id=role_id,
                    error_code=error.code,
                    status="failed",
                )

    prompt_block = format_search_results_for_prompt(
        responses,
        extracted_by_url=extracted_by_url,
    )
    sources_markdown = format_search_sources_markdown(responses)
    status: WebSearchPipelineStatus = "searched" if responses else "failed"
    log_event("web_search_completed", task_id=task_id, role_id=role_id, status=status)
    return WebSearchPipelineResult(
        effective_mode=effective_mode,
        status=status,
        queries=queries,
        responses=tuple(responses),
        extracted_count=len(extracted_by_url),
        prompt_block=prompt_block,
        sources_markdown=sources_markdown,
    )
