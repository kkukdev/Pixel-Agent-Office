"""작업 API 요청·응답 스키마 및 요약 필드 정규화 모듈"""

from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.modules.projects.repository_settings import ReviewPublishMode
from app.modules.orchestration.snapshot_qa_repository import SnapshotQaStatus
from app.modules.permissions.change_request_repository import ChangeDecision, ChangeFollowUp
from app.modules.tasks.task_repository import CommandRoutingMode
from app.modules.permissions.tool_permissions import DEFAULT_PERMISSION_MODE, PermissionMode
from app.modules.research.search_trace import SearchStopReason, WebSearchMode, WebSearchPipelineStatus
from app.modules.runtimes.contracts import ProfileId, RuntimeCommandInput, RuntimeErrorCode, RuntimeKind, RuntimeStatus, SelectionMode


TaskKind = Literal["review", "command", "research", "task"]
SUMMARY_MAX_LENGTH = 120


class CommandRequest(BaseModel):
    """에이전트 명령 또는 PM 자동 계획 등록 요청 스키마"""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    instruction: str = Field(min_length=1, description="에이전트에게 전달할 명령")
    role_id: str | None = Field(
        default=None,
        pattern=r"^[a-z0-9][a-z0-9-]*$",
        description="명령을 받을 역할. 명령 첫머리의 @역할로도 지정할 수 있음",
    )
    routing_mode: CommandRoutingMode | None = Field(
        default=None,
        description="직접 실행 또는 PM 자동 계획. 생략하면 역할 지정에 따라 결정",
    )
    project_id: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9-]*$")
    runtime: RuntimeCommandInput | None = None
    snapshot_qa: bool = Field(default=False, strict=True, description="스냅샷이 고정된 PM 자동 계획에 구조화된 QA 추가")
    permission_mode: PermissionMode = DEFAULT_PERMISSION_MODE
    web_search_mode: WebSearchMode | None = Field(
        default=None,
        description="웹 검색 모드(auto/on/off, 생략 시 역할 기본값 적용)",
    )


def _format_utc_iso(value: Any) -> str | None:
    """SQLite 타임스탬프 또는 datetime 객체를 UTC ISO-8601 문자열로 변환"""
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return None
        if "T" in stripped:
            return stripped if stripped.endswith("Z") or "+" in stripped else f"{stripped}Z"
        return f"{stripped.replace(' ', 'T', 1)}Z"
    return None


def _summarize_instruction(instruction: str | None) -> str | None:
    """명령 본문의 첫 유효 줄을 최대 요약 길이 이내의 한 줄 문자열로 축약"""
    if not instruction:
        return None
    first_line = next((line.strip() for line in instruction.splitlines() if line.strip()), "")
    collapsed = " ".join(first_line.split())
    if not collapsed:
        return None
    if len(collapsed) <= SUMMARY_MAX_LENGTH:
        return collapsed
    return f"{collapsed[: SUMMARY_MAX_LENGTH - 1]}…"


def _extract_task_summary_fields(row: Mapping[str, Any]) -> dict[str, Any]:
    """작업 조회 행에서 작업 유형·역할·한 줄 요약·생성 시각 등 공통 요약 필드 추출"""
    pull_number = row.get("review_pull_number")
    schedule_id = row.get("research_schedule_id")
    command_role_id = row.get("command_role_id")
    command_instruction = row.get("command_instruction")

    # 조인된 메타데이터 존재 여부에 따라 review -> research -> command -> task 순으로 유형 판별
    if pull_number is not None:
        task_kind: TaskKind = "review"
        role_id = command_role_id or "developer"
        summary = f"PR #{pull_number} 리뷰"
    elif schedule_id is not None:
        task_kind = "research"
        role_id = command_role_id or "researcher"
        summary = _summarize_instruction(command_instruction) or "정기 리서치"
    elif command_role_id is not None:
        task_kind = "command"
        role_id = command_role_id
        summary = _summarize_instruction(command_instruction)
    else:
        task_kind = "task"
        role_id = None
        summary = None

    return {
        "task_kind": task_kind,
        "role_id": role_id,
        "summary": summary,
        "pull_number": pull_number,
        "permission_mode": row.get("permission_mode"),
        "created_at": _format_utc_iso(row.get("created_at")),
    }


class TaskSummary(BaseModel):
    """작업 목록 조회 응답 항목 스키마"""

    task_id: UUID
    target_repo_id: int | None
    status: str
    task_kind: TaskKind = "task"
    role_id: str | None = None
    summary: str | None = None
    pull_number: int | None = None
    permission_mode: PermissionMode | None = None
    created_at: str | None = None


def _task_summary_from_row(row: Mapping[str, Any]) -> TaskSummary:
    """작업 DB 행을 `TaskSummary` 응답 모델로 변환"""
    return TaskSummary.model_validate({**row, **_extract_task_summary_fields(row)})


class PendingPermissionRequest(BaseModel):
    """승인 대기 중인 임시 도구 권한 요청 응답 스키마"""

    request_id: UUID
    tool_action: str
    resource_repo_id: str
    reason: str


class RequirementChangeRequest(BaseModel):
    """요구사항 변경 제안 및 사용자 결정 상태 응답 스키마"""

    request_id: UUID
    original_requirement: str
    proposed_change: str
    reason: str
    impact: str
    alternatives: str | None
    status: Literal["pending", "approved", "denied"]
    follow_up: ChangeFollowUp | None


class TaskCommand(BaseModel):
    """역할 명령 작업의 라우팅 및 지시 본문 응답 스키마"""

    role_id: str
    routing_mode: CommandRoutingMode
    instruction: str


class ReviewPublication(BaseModel):
    """PR 리뷰 보고서의 GitHub 게시 정책 및 결과 응답 스키마"""

    mode: ReviewPublishMode
    github_url: str | None
    error_code: str | None


class TaskSearchRoundTrace(BaseModel):
    """단일 웹 검색 회전의 실행 건수·추출 건수·충분성 판정 응답 스키마"""

    round_number: int = Field(ge=1)
    query_count: int = Field(ge=0)
    result_count: int = Field(ge=0)
    extracted_count: int = Field(ge=0)
    sufficient: bool | None = None


class TaskSearchTrace(BaseModel):
    """작업 상세 조회용 다회전 웹 검색 조사 과정 요약 응답 스키마"""

    effective_mode: WebSearchMode
    status: WebSearchPipelineStatus
    rounds_completed: int = Field(ge=0)
    max_rounds: int = Field(ge=1)
    total_queries: int = Field(ge=0)
    extracted_count: int = Field(ge=0)
    source_count: int = Field(ge=0)
    stop_reason: SearchStopReason
    rounds: list[TaskSearchRoundTrace] = Field(default_factory=list)


def parse_task_search_trace(raw: str | None) -> TaskSearchTrace | None:
    """DB에 저장된 `search_trace_json` 문자열을 안전하게 `TaskSearchTrace`로 복원"""
    if not raw or not isinstance(raw, str):
        return None
    try:
        return TaskSearchTrace.model_validate_json(raw)
    except ValidationError:
        return None


class TaskRuntimeDetail(BaseModel):
    """선택 방식과 실제 런타임의 공개 상태, 인증정보와 작업 공간 식별자 제외"""

    mode: SelectionMode
    profile_id: str
    runtime: RuntimeKind
    status: RuntimeStatus | Literal["queued"]
    error_code: RuntimeErrorCode | None = None
    quota_reset_at: int | None = None


class TaskDetail(TaskSummary):
    """작업 상세 조회 응답 스키마"""

    parent_task_id: UUID | None = Field(default=None, description="계획에서 생성된 하위 작업의 부모 작업 ID")
    priority: int
    permission_mode: PermissionMode
    web_search_mode: WebSearchMode | None = None
    search_trace: TaskSearchTrace | None = None
    command: TaskCommand | None = None
    runtime: TaskRuntimeDetail | None = None
    workspace_project_id: ProfileId | None = Field(default=None, exclude_if=lambda value: value is None)
    snapshot_qa: SnapshotQaStatus | None = None
    pending_permission_request: PendingPermissionRequest | None = None
    change_request: RequirementChangeRequest | None = None
    review_publication: ReviewPublication | None = None
    result_markdown: str | None
    error_code: str | None = Field(
        description="실패 원인 코드. 저장된 오류 코드가 없으면 null.",
    )


class TaskPermissionDecision(BaseModel):
    """임시 도구 권한 요청 승인·거절 요청 스키마"""

    model_config = ConfigDict(extra="forbid")

    decision: Literal["approved", "denied"]


class TaskChangeDecision(BaseModel):
    """요구사항 변경안 승인·거절 요청 스키마"""

    model_config = ConfigDict(extra="forbid")

    decision: ChangeDecision


class TaskChangeFollowUp(BaseModel):
    """거절된 요구사항 변경안의 후속 진행 방향 선택 스키마"""

    model_config = ConfigDict(extra="forbid")

    follow_up: ChangeFollowUp


class TaskPriorityUpdate(BaseModel):
    """대기 중인 작업의 우선순위 변경 요청 스키마"""

    model_config = ConfigDict(extra="forbid")

    priority: int = Field(
        strict=True,
        ge=-(2**53 - 1),
        le=2**53 - 1,
        description="높은 값부터 실행하며, 같은 값이면 먼저 등록한 작업을 실행한다.",
    )
