from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.projects.repository_settings import ReviewPublishMode
from app.tasks.change_request_repository import ChangeDecision, ChangeFollowUp
from app.tasks.task_repository import CommandRoutingMode
from app.tasks.tool_permissions import DEFAULT_PERMISSION_MODE, PermissionMode


TaskKind = Literal["review", "command", "research", "task"]
SUMMARY_MAX_LENGTH = 120


class CommandRequest(BaseModel):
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
    permission_mode: PermissionMode = DEFAULT_PERMISSION_MODE


def _format_utc_iso(value: Any) -> str | None:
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
    pull_number = row.get("review_pull_number")
    schedule_id = row.get("research_schedule_id")
    command_role_id = row.get("command_role_id")
    command_instruction = row.get("command_instruction")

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
    return TaskSummary.model_validate({**row, **_extract_task_summary_fields(row)})


class PendingPermissionRequest(BaseModel):
    request_id: UUID
    tool_action: str
    resource_repo_id: str
    reason: str


class RequirementChangeRequest(BaseModel):
    request_id: UUID
    original_requirement: str
    proposed_change: str
    reason: str
    impact: str
    alternatives: str | None
    status: Literal["pending", "approved", "denied"]
    follow_up: ChangeFollowUp | None


class TaskCommand(BaseModel):
    role_id: str
    routing_mode: CommandRoutingMode
    instruction: str


class ReviewPublication(BaseModel):
    mode: ReviewPublishMode
    github_url: str | None
    error_code: str | None


class TaskDetail(TaskSummary):
    parent_task_id: UUID | None = Field(default=None, description="계획에서 생성된 하위 작업의 부모 작업 ID")
    priority: int
    permission_mode: PermissionMode
    command: TaskCommand | None = None
    pending_permission_request: PendingPermissionRequest | None = None
    change_request: RequirementChangeRequest | None = None
    review_publication: ReviewPublication | None = None
    result_markdown: str | None
    error_code: str | None = Field(
        description="실패 원인 코드. 저장된 오류 코드가 없으면 null.",
    )


class TaskPermissionDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approved", "denied"]


class TaskChangeDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: ChangeDecision


class TaskChangeFollowUp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    follow_up: ChangeFollowUp


class TaskPriorityUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    priority: int = Field(
        strict=True,
        ge=-(2**53 - 1),
        le=2**53 - 1,
        description="높은 값부터 실행하며, 같은 값이면 먼저 등록한 작업을 실행한다.",
    )
