"""작업 목록·상세·계획 조회, 명령 등록 및 우선순위 변경 유스케이스"""

from collections.abc import Callable, Mapping
from uuid import UUID

from app.core.operational_log import log_event
from app.modules.agents.agent_settings import load_agent_settings
from app.modules.orchestration.handoff_repository import PlanSnapshot
from app.modules.orchestration.snapshot_qa_repository import SnapshotQaStatus
from app.modules.projects.repository_settings import AllowedRepository
from app.modules.runtimes.contracts import RuntimeCommandChoice, RuntimeSelection
from app.modules.runtimes.runtime_profiles import load_runtime_profiles, pin_runtime_choice, require_project_snapshot
from app.modules.tasks.command_repository import FIXTURE_COMMAND_INSTRUCTION
from app.modules.tasks.task_query_repository import get_task, list_tasks
from app.modules.tasks.task_repository import create_command_task, update_queued_task_priority
from app.modules.tasks.task_schemas import (
    CommandRequest,
    PendingPermissionRequest,
    RequirementChangeRequest,
    ReviewPublication,
    TaskCommand,
    TaskDetail,
    TaskRuntimeDetail,
    TaskSummary,
    _extract_task_summary_fields,
    _task_summary_from_row,
    parse_task_search_trace,
)
from app.modules.orchestration.plan_repository import PlannedTask, read_task_plan


class TaskNotFoundError(LookupError):
    """조회·갱신할 작업 또는 PM 계획의 부모 작업이 없는 경우의 예외"""


class TaskPriorityConflictError(ValueError):
    """대기 상태가 아닌 작업의 우선순위 변경 예외"""


class InvalidCommandError(ValueError):
    """명령 지시와 역할 또는 실행 방식 검증 실패 예외"""


class CommandProjectNotFoundError(LookupError):
    """명령에 지정한 프로젝트가 현재 접근 가능 범위에 없는 경우의 예외"""


def get_task_summaries(limit: int, offset: int) -> list[TaskSummary]:
    """최신 등록순 조회 행을 SSE와 공용으로 사용하는 작업 요약 모델로 변환"""
    return [
        _task_summary_from_row(task)
        for task in list_tasks(limit=limit, offset=offset)
    ]


def get_task_detail(task_id: str) -> TaskDetail:
    """작업 본체와 검색 이력·명령·권한·변경 요청·리뷰 게시 정보를 조합"""
    task = get_task(task_id)

    if task is None:
        raise TaskNotFoundError("작업을 찾을 수 없습니다.")

    detail = TaskDetail.model_validate({**task, **_extract_task_summary_fields(task)})
    if task["snapshot_qa_json"] is not None:
        detail.snapshot_qa = SnapshotQaStatus.model_validate_json(task["snapshot_qa_json"])
    detail.search_trace = parse_task_search_trace(task["search_trace_json"])
    choice = RuntimeCommandChoice.model_validate_json(task["runtime_choice"]) if task["runtime_choice"] is not None else None
    # Explorer로 연결할 프로젝트만 제공하고 파일 조회 권한은 Workspace API에서 재확인
    if task["plan_workspace_project_id"] is not None:
        if len(task["plan_workspace_sha"]) == 40:
            detail.workspace_project_id = task["plan_workspace_project_id"]
    elif choice is not None and choice.workspace is not None and len(choice.workspace.snapshot_sha) == 40:
        detail.workspace_project_id = choice.project_id
    if task["runtime_status"] is not None:
        detail.runtime = TaskRuntimeDetail(
            mode=task["runtime_mode"], profile_id=task["runtime_profile_id"], runtime=task["runtime_kind"],
            status=task["runtime_status"], error_code=task["runtime_error_code"],
            quota_reset_at=task["runtime_quota_reset_at"],
        )
    elif choice is not None:
        detail.runtime = TaskRuntimeDetail(
            mode=choice.selection.mode, profile_id=choice.profile.profile_id,
            runtime=choice.profile.runtime, status="queued",
        )
    if task["review_publish_mode"] is not None:
        detail.review_publication = ReviewPublication(
            mode=task["review_publish_mode"],
            github_url=task["github_review_url"],
            error_code=task["review_publication_error"],
        )
    if task["command_role_id"] is not None:
        detail.command = TaskCommand(
            role_id=task["command_role_id"],
            routing_mode=task["command_routing_mode"],
            instruction=task["command_instruction"],
        )

    if task["permission_request_id"] is not None:
        detail.pending_permission_request = PendingPermissionRequest(
            request_id=UUID(task["permission_request_id"]),
            tool_action=task["permission_tool_action"],
            resource_repo_id=str(task["permission_resource_repo_id"]),
            reason=task["permission_reason"],
        )

    if task["change_request_id"] is not None:
        detail.change_request = RequirementChangeRequest(
            request_id=UUID(task["change_request_id"]),
            original_requirement=task["change_original_requirement"],
            proposed_change=task["change_proposed_change"],
            reason=task["change_reason"],
            impact=task["change_impact"],
            alternatives=task["change_alternatives"],
            status=task["change_status"],
            follow_up=task["change_follow_up"],
        )

    return detail


def get_command_plan(task_id: str) -> list[PlannedTask]:
    """PM 작업의 하위 단계와 선행 작업 관계를 저장 순서로 조회"""
    plan = read_task_plan(task_id)
    if plan is None:
        raise TaskNotFoundError("PM 작업을 찾을 수 없습니다.")
    return plan


def set_task_priority(task_id: str, priority: int) -> None:
    """대기 작업의 우선순위를 변경하고 미존재·상태 충돌을 구분"""
    result = update_queued_task_priority(task_id, priority)
    if result == "not_found":
        raise TaskNotFoundError("작업을 찾을 수 없습니다.")
    if result == "not_queued":
        raise TaskPriorityConflictError("대기 중인 작업만 우선순위를 변경할 수 있습니다.")


def enqueue_command(
    request: CommandRequest,
    *,
    load_reviewable_repositories: Callable[[], Mapping[str, AllowedRepository]],
) -> TaskSummary:
    """역할·실행 방식을 검증한 뒤 허용 프로젝트 확인 및 대기 명령 등록

    Args:
        request: 검증할 명령 지시와 역할·실행·검색 설정
        load_reviewable_repositories: 프로젝트를 지정한 경우 사용할 요청별 접근 가능 저장소 조회 함수
    """
    instruction = request.instruction
    # `@dev` 별칭은 내부 역할 ID `developer`로 정규화
    role_id = "developer" if request.role_id == "dev" else request.role_id
    first_word, *remainder = instruction.split(maxsplit=1)
    if first_word.startswith("@"):
        mentioned_role = first_word[1:]
        if mentioned_role == "dev":
            mentioned_role = "developer"
        if role_id is not None and role_id != mentioned_role:
            raise InvalidCommandError("선택한 역할과 명령에 지정한 역할이 다릅니다.")
        if not remainder:
            raise InvalidCommandError("역할 뒤에 전달할 명령을 입력해 주세요.")
        role_id = mentioned_role
        instruction = remainder[0]

    routing_mode = request.routing_mode or ("orchestrated" if role_id is None else "direct")
    if routing_mode == "orchestrated":
        if role_id not in (None, "pm"):
            raise InvalidCommandError("자동 계획은 PM 역할에만 요청할 수 있습니다.")
        role_id = "pm"
    elif role_id is None:
        raise InvalidCommandError("직접 명령을 받을 역할을 지정해 주세요.")

    agents = load_agent_settings()

    if all(role.role_id != role_id for role in agents.roles):
        raise InvalidCommandError("오피스에 설정된 에이전트 역할을 지정해 주세요.")
    automatic_plan = routing_mode == "orchestrated" and request.runtime is not None
    if request.snapshot_qa and not automatic_plan:
        raise InvalidCommandError("스냅샷 QA는 자동 런타임을 지정한 PM 계획에서 사용할 수 있습니다.")
    if automatic_plan and (
        request.runtime.mode != "automatic" or request.runtime.capability != "text" or request.project_id is None
    ):
        raise InvalidCommandError("PM 자동 런타임 계획에는 프로젝트와 자동 텍스트 모드를 지정해 주세요.")
    if request.runtime is not None and not automatic_plan and (
        role_id == "pm" or instruction == FIXTURE_COMMAND_INSTRUCTION
    ):
        raise InvalidCommandError("이 명령에는 런타임 선택을 적용할 수 없습니다.")

    target_repo_id = None
    # 명령·역할 검증을 마친 프로젝트 지정 요청에만 저장소 접근 범위 조회
    if request.project_id is not None:
        repository = load_reviewable_repositories().get(request.project_id)
        if repository is None:
            raise CommandProjectNotFoundError("접근 가능한 프로젝트를 찾을 수 없습니다.")
        target_repo_id = repository.repo_id

    runtime_choice = None
    plan_snapshot = None
    if request.runtime is not None:
        try:
            if automatic_plan and request.project_id is not None:
                workspace = require_project_snapshot(load_runtime_profiles(), request.project_id)
                plan_snapshot = PlanSnapshot(project_id=request.project_id, **workspace.model_dump())
            else:
                runtime_choice = pin_runtime_choice(
                    role_id, project_id=request.project_id, capability=request.runtime.capability,
                    selection=RuntimeSelection(mode=request.runtime.mode, profile_id=request.runtime.profile_id),
                )
        except (OSError, ValueError):
            raise InvalidCommandError("선택한 런타임과 프로젝트 설정을 확인해 주세요.") from None

    task_id = create_command_task(
        role_id=role_id,
        routing_mode=routing_mode,
        instruction=instruction,
        target_repo_id=target_repo_id,
        permission_mode=request.permission_mode,
        web_search_mode=request.web_search_mode,
        runtime_choice=runtime_choice,
        plan_snapshot=plan_snapshot,
        snapshot_qa=request.snapshot_qa,
    )
    log_event(
        "command_task_created",
        task_id=task_id,
        role_id=role_id,
        project_id=request.project_id,
        operation=routing_mode,
        status="queued",
    )
    return TaskSummary(task_id=UUID(task_id), target_repo_id=target_repo_id, status="queued")
