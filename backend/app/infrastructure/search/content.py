"""웹 검색 URL·텍스트 정제와 추출 본문 문자 예산 처리"""

import re
from collections.abc import Sequence
from urllib.parse import urlsplit


MAX_QUERY_LENGTH = 400
MAX_URL_LENGTH = 2048
MIN_EXTRACT_PARTIAL_CHARS = 40

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_WHITESPACE_RE = re.compile(r"\s+")
_INLINE_WHITESPACE_RE = re.compile(r"[ \t]+")
_PARAGRAPH_SPLIT_RE = re.compile(r"\n{2,}")
_TOKEN_RE = re.compile(r"[A-Za-z0-9가-힣][A-Za-z0-9가-힣._/-]{1,}")
_CLOSING_TAG_RE = re.compile(r"</\s*web_search_results\s*>", re.IGNORECASE)


def sanitize_search_url(raw_url: object) -> str | None:
    """외부 검색 결과 URL의 스킴(`http`/`https`)·호스트·길이 안전 검증

    Args:
        raw_url: 공급자 응답에서 수신한 원본 URL 값

    Returns:
        검증을 통과한 URL 문자열 또는 차단 시 `None`
    """
    if not isinstance(raw_url, str):
        return None
    cleaned = _CONTROL_CHARS_RE.sub("", raw_url).strip()
    if not cleaned or len(cleaned) > MAX_URL_LENGTH or any(char.isspace() for char in cleaned):
        return None
    parsed = urlsplit(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return None
    return cleaned


def sanitize_search_text(raw_text: object, *, max_length: int) -> str:
    """제어 문자 제거·공백 정규화 및 최대 길이 절단을 적용한 안전한 텍스트 정제

    Args:
        raw_text: 공급자 응답의 원본 제목·스니펫 문자열
        max_length: 허용 최대 문자 수

    Returns:
        정제된 단일 행 텍스트 문자열
    """
    if not isinstance(raw_text, str):
        return ""
    without_controls = _CONTROL_CHARS_RE.sub(" ", raw_text)
    normalized = _WHITESPACE_RE.sub(" ", without_controls).strip()
    # 프롬프트 경계 태그 탈출 시도 무력화
    normalized = _CLOSING_TAG_RE.sub("[/web_search_results]", normalized)
    if len(normalized) <= max_length:
        return normalized
    return normalized[: max_length - 1].rstrip() + "…"


def _sanitize_extract_paragraphs(raw_content: object) -> list[str]:
    """추출 본문에서 제어 문자 제거, 경계 태그 무력화 및 문단 단위 정규화 수행"""
    if not isinstance(raw_content, str):
        return []
    normalized_newlines = raw_content.replace("\r\n", "\n").replace("\r", "\n")
    without_controls = _CONTROL_CHARS_RE.sub(" ", normalized_newlines)
    safe_text = _CLOSING_TAG_RE.sub("[/web_search_results]", without_controls)

    paragraphs: list[str] = []
    for raw_block in _PARAGRAPH_SPLIT_RE.split(safe_text):
        cleaned_lines = [
            _INLINE_WHITESPACE_RE.sub(" ", line).strip()
            for line in raw_block.split("\n")
        ]
        joined = "\n".join(line for line in cleaned_lines if line)
        if joined:
            paragraphs.append(joined)
    return paragraphs


def _extract_focus_keywords(focus_terms: Sequence[str]) -> tuple[str, ...]:
    """검색 쿼리·지시 문구에서 본문 문단 우선 선별용 소문자 키워드 추출"""
    seen: set[str] = set()
    keywords: list[str] = []
    for term in focus_terms:
        if not isinstance(term, str):
            continue
        for match in _TOKEN_RE.findall(term.lower()):
            if match not in seen:
                seen.add(match)
                keywords.append(match)
    return tuple(keywords)


def _clamp_with_ellipsis(text: str, max_chars: int) -> str:
    """문자열을 지정 길이 이하로 안전하게 절단하고 말줄임표 부여"""
    if max_chars <= 0:
        return ""
    if len(text) <= max_chars:
        return text
    if max_chars == 1:
        return "…"
    return text[: max_chars - 1].rstrip() + "…"


def trim_extracted_content(
    raw_content: object,
    *,
    max_chars: int,
    focus_terms: Sequence[str] = (),
) -> tuple[str, bool]:
    """추출 본문을 도입 문단 + 키워드 관련 문단 우선 전략으로 지정 예산 이내 절단

    Args:
        raw_content: 외부 추출 API에서 수신한 원본 본문 문자열
        max_chars: 허용 최대 문자 수
        focus_terms: 관련 문단 가중치 산출용 검색 쿼리·주제어 목록

    Returns:
        `(정제·절단된 본문 문자열, 절단 발생 여부)` 튜플
    """
    if max_chars <= 0:
        return "", False

    paragraphs = _sanitize_extract_paragraphs(raw_content)
    if not paragraphs:
        return "", False

    full_text = "\n\n".join(paragraphs)
    if len(full_text) <= max_chars:
        return full_text, False

    if len(paragraphs[0]) >= max_chars:
        return _clamp_with_ellipsis(paragraphs[0], max_chars), True

    # 첫 도입 문단은 항상 보존하고 남은 예산에 키워드 적중도가 높은 문단을 우선 배치
    selected_indices: list[int] = [0]
    used_chars = len(paragraphs[0])
    keywords = _extract_focus_keywords(focus_terms)

    def _score_paragraph(index: int) -> tuple[int, int]:
        """키워드 적중 수와 원래 문단 순서에 따른 우선순위 반환"""
        if not keywords:
            return (0, -index)
        lowered = paragraphs[index].lower()
        hits = sum(1 for keyword in keywords if keyword in lowered)
        return (hits, -index)

    remaining_indices = sorted(range(1, len(paragraphs)), key=_score_paragraph, reverse=True)
    overflow_candidate: int | None = None
    # 절단 표시("…") 부착 여유분 1자를 예약해 예산 초과 방지
    budget_with_suffix = max(1, max_chars - 1)

    for index in remaining_indices:
        candidate_len = len(paragraphs[index]) + 2
        if used_chars + candidate_len <= budget_with_suffix:
            selected_indices.append(index)
            used_chars += candidate_len
        elif overflow_candidate is None:
            overflow_candidate = index

    selected_indices.sort()
    chosen_blocks = [paragraphs[index] for index in selected_indices]

    # 남은 예산이 충분하면 가장 관련도 높은 미포함 문단의 앞부분을 추가 발췌
    remaining_budget = max_chars - used_chars - 2
    if overflow_candidate is not None and remaining_budget >= MIN_EXTRACT_PARTIAL_CHARS:
        excerpt = _clamp_with_ellipsis(paragraphs[overflow_candidate], remaining_budget)
        if excerpt:
            insert_pos = sum(1 for idx in selected_indices if idx < overflow_candidate)
            chosen_blocks.insert(insert_pos, excerpt)
            assembled = "\n\n".join(chosen_blocks)
            return _clamp_with_ellipsis(assembled, max_chars), True

    assembled = "\n\n".join(chosen_blocks)
    if len(assembled) < max_chars and not assembled.endswith("…"):
        return f"{assembled}…", True
    return _clamp_with_ellipsis(assembled, max_chars), True
