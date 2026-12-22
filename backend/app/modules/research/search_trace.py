"""웹 검색 모드·상태·중단 사유와 저장 이력 직렬화 계약"""

import json
from dataclasses import dataclass
from typing import Literal


WebSearchMode = Literal["auto", "on", "off"]
WebSearchPipelineStatus = Literal["disabled", "skipped_no_key", "not_needed", "searched", "failed"]
SearchStopReason = Literal[
    "disabled",
    "skipped_no_key",
    "not_needed",
    "sufficient",
    "max_rounds",
    "query_budget",
    "time_budget",
    "no_new_queries",
    "search_failed",
]


@dataclass(frozen=True)
class SearchRoundTrace:
    """단일 검색 회전의 실행 건수·추출 건수·충분성 판정 메타데이터"""

    round_number: int
    query_count: int
    result_count: int
    extracted_count: int
    sufficient: bool | None = None

    def to_dict(self) -> dict[str, object]:
        """JSON 직렬화용 회전 메타데이터 사전 반환"""
        return {
            "round_number": self.round_number,
            "query_count": self.query_count,
            "result_count": self.result_count,
            "extracted_count": self.extracted_count,
            "sufficient": self.sufficient,
        }


@dataclass(frozen=True)
class WebSearchTrace:
    """작업 상세 저장 및 UI 표시용 다회전 웹 검색 과정 요약"""

    effective_mode: WebSearchMode
    status: WebSearchPipelineStatus
    rounds_completed: int
    max_rounds: int
    total_queries: int
    extracted_count: int
    source_count: int
    stop_reason: SearchStopReason
    rounds: tuple[SearchRoundTrace, ...] = ()

    def to_dict(self) -> dict[str, object]:
        """JSON 직렬화 및 API 응답용 요약 사전 반환"""
        return {
            "effective_mode": self.effective_mode,
            "status": self.status,
            "rounds_completed": self.rounds_completed,
            "max_rounds": self.max_rounds,
            "total_queries": self.total_queries,
            "extracted_count": self.extracted_count,
            "source_count": self.source_count,
            "stop_reason": self.stop_reason,
            "rounds": [item.to_dict() for item in self.rounds],
        }


def serialize_search_trace(trace: WebSearchTrace | None) -> str | None:
    """웹 검색 조사 과정 요약을 DB 저장용 JSON 문자열로 직렬화"""
    if trace is None:
        return None
    return json.dumps(trace.to_dict(), ensure_ascii=False, separators=(",", ":"))
