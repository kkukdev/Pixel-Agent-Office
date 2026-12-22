"""웹 검색 계획·충분성 응답의 JSON 파싱과 검색어 정제 및 중복 제거"""

import json

from app.infrastructure.search.content import MAX_QUERY_LENGTH, sanitize_search_text


MAX_PIPELINE_QUERIES = 3


def normalize_query_key(query: str) -> str:
    """중복 쿼리 비교용 소문자·단일 공백 정규화 키 생성"""
    return " ".join(query.lower().split())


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


def _dedupe_queries(
    raw_queries: list[object],
    *,
    limit: int,
    exclude_keys: set[str] | None = None,
) -> tuple[str, ...]:
    """쿼리 목록을 정제하고 기존 실행 쿼리와 중복 없이 최대 개수만큼 추출"""
    if limit <= 0:
        return ()

    deduped: list[str] = []
    seen_keys: set[str] = set(exclude_keys) if exclude_keys else set()
    for candidate in raw_queries:
        if not isinstance(candidate, str):
            continue
        cleaned = sanitize_search_text(candidate, max_length=MAX_QUERY_LENGTH)
        if not cleaned:
            continue
        key = normalize_query_key(cleaned)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        deduped.append(cleaned)
        if len(deduped) >= limit:
            break
    return tuple(deduped)


def _parse_query_response(
    raw_response: str,
    *,
    flag_name: str,
    default_flag: bool,
    limit: int,
    exclude_keys: set[str] | None = None,
) -> tuple[bool, bool, tuple[str, ...]]:
    """유효한 판단값 보존 및 배열 형식·쿼리 중복 검증"""
    try:
        payload = json.loads(_strip_json_wrapper(raw_response))
    except ValueError:
        return False, default_flag, ()
    if not isinstance(payload, dict):
        return False, default_flag, ()

    flag = payload.get(flag_name)
    if not isinstance(flag, bool):
        return False, default_flag, ()
    raw_queries = payload.get("queries", [])
    if not isinstance(raw_queries, list):
        return False, flag, ()

    return True, flag, _dedupe_queries(raw_queries, limit=limit, exclude_keys=exclude_keys)


def parse_search_plan(raw_response: str) -> tuple[bool, bool, tuple[str, ...]]:
    """검색 계획에서 파싱 성공 여부·검색 필요 여부·최초 검색어 반환"""
    return _parse_query_response(
        raw_response, flag_name="should_search", default_flag=False, limit=MAX_PIPELINE_QUERIES,
    )


def parse_sufficiency_evaluation(
    raw_response: str,
    *,
    max_queries: int,
    exclude_keys: set[str],
) -> tuple[bool, bool, tuple[str, ...]]:
    """충분성 응답에서 성공 여부·충분 여부·미실행 보강 검색어 반환"""
    return _parse_query_response(
        raw_response,
        flag_name="sufficient",
        default_flag=True,
        limit=max_queries,
        exclude_keys=exclude_keys,
    )
