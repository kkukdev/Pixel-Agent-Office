from collections.abc import AsyncIterator, Mapping
from datetime import datetime, timezone
from typing import Annotated, Any, Literal
from uuid import UUID
from asyncio import sleep

import httpx2
from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, ConfigDict, Field
from ruamel.yaml.error import YAMLError

from app.agent_settings import AgentSettings, AgentSettingsError, load_agent_settings
from app.auth.github_auth import GitHubSession, github_auth_router, require_github_session
from app.integrations.github_app import (
    GitHubReviewPublicationError,
    PullRequestSummary,
    list_user_repository_pairs,
    list_open_pull_requests,
    pull_request_exists,
)
from app.integrations.github_webhook import github_webhook_router
from app.operations_router import operations_router
from app.projects.repository_settings import AllowedRepository, ReviewPublishMode, load_allowed_repositories
from app.provider_settings_router import provider_settings_router
from app.tasks.change_request_repository import (
    ChangeDecision,
    ChangeFollowUp,
    choose_change_follow_up,
    decide_requirement_change,
)
from app.tasks.external_execution_repository import reserve_manual_external_execution
from app.tasks.permission_repository import decide_review_permission
from app.tasks.plan_repository import PlannedTask, TaskPlanRequest, read_task_plan, save_task_plan
from app.tasks.research_schedule_router import research_schedules_router
from app.tasks.review_publication_repository import (
    extract_report_commit_shas,
    publish_review_report,
    read_manual_publication_target,
    save_manual_review_publication_result,
)
from app.tasks.task_leases import LeasedOfficeSeat, read_leased_office_seats
from app.tasks.task_repository import (
    CommandRoutingMode,
    create_command_task,
    create_review_task,
    get_task,
    list_task_status_events,
    list_tasks,
    read_task_snapshot,
    count_active_reviews,
    update_queued_task_priority,
)
from app.tasks.tool_permissions import DEFAULT_PERMISSION_MODE, PermissionMode


app = FastAPI(title="Pixel Agent Office API")

tasks_router = APIRouter(
    prefix="/api/tasks",
    dependencies=[Depends(require_github_session)],
    responses={
        401: {"description": "GitHub 세션이 없거나 유효하지 않음"},
    },
)

projects_router = APIRouter(
    prefix="/api/projects",
)


class ProjectSummary(BaseModel):
    project_id: str


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pull_number: int = Field(
        strict=True,
        gt=0,
        le=2**63 - 1,
        description="리뷰할 GitHub PR 번호",
    )
    permission_mode: PermissionMode = Field(
        default=DEFAULT_PERMISSION_MODE,
        description="리뷰 작업에 저장할 권한 모드",
    )


class ReviewAccepted(BaseModel):
    task_id: UUID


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


TaskKind = Literal["review", "command", "research", "task"]
SUMMARY_MAX_LENGTH = 120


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


class DeveloperReviewStatus(BaseModel):
    queued: int
    running: int


class OfficeAgentSettings(AgentSettings):
    leased_seats: list[LeasedOfficeSeat] = Field(
        description="유효한 실행 임대가 점유한 좌석과 점유 당시의 역할·외형",
    )


@app.get("/api/health", summary="API 서버 상태 확인")
def health_check() -> dict[str, str]:
    """
    API 서버가 HTTP 요청에 응답하는지 확인
    """
    return {"status": "ok"}


@app.get(
    "/api/office/developer-status",
    dependencies=[Depends(require_github_session)],
    summary="Developer 리뷰 상태 조회",
)
def read_developer_status() -> DeveloperReviewStatus:
    queued, running = count_active_reviews()
    return DeveloperReviewStatus(queued=queued, running=running)


@app.get(
    "/api/office/agents",
    dependencies=[Depends(require_github_session)],
    summary="에이전트 역할과 좌석 설정 조회",
    responses={
        401: {"description": "GitHub 세션이 없거나 유효하지 않음"},
        503: {"description": "에이전트 설정을 읽거나 검증할 수 없음"},
    },
)
def read_office_agents() -> OfficeAgentSettings:
    """설정의 좌석 배치와 실행 중인 작업의 좌석을 함께 반환한다."""
    try:
        settings = load_agent_settings()
    except AgentSettingsError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    return OfficeAgentSettings(roles=settings.roles, leased_seats=read_leased_office_seats())


@app.get(
    "/api/events",
    response_class=EventSourceResponse,
    dependencies=[Depends(require_github_session)],
    summary="작업 상태 이벤트 구독",
    responses={401: {"description": "GitHub 세션이 없거나 유효하지 않음"}},
)
async def stream_task_events(
    request: Request,
    last_event_id: Annotated[
        int | None,
        Header(alias="Last-Event-ID", ge=0, le=2**63 - 1),
    ] = None,
) -> AsyncIterator[ServerSentEvent]:
    """
    최초 목록을 보내고 이후 상태 변경을 이벤트 ID 순서로 전송
    """
    try:
        oldest_id, newest_id, tasks = await run_in_threadpool(read_task_snapshot)
        require_github_session(request)

        if last_event_id is None or not oldest_id - 1 <= last_event_id <= newest_id:
            cursor = newest_id
            yield ServerSentEvent(
                event="task_snapshot",
                id=str(cursor),
                data={
                    "tasks": [
                        _task_summary_from_row(task).model_dump(mode="json")
                        for task in tasks
                    ],
                },
            )
        else:
            cursor = last_event_id

        while True:
            events = await run_in_threadpool(list_task_status_events, cursor)
            require_github_session(request)

            for row in events:
                cursor = row["id"]
                yield ServerSentEvent(
                    event="task_status_changed",
                    id=str(cursor),
                    data={
                        "task_id": row["task_id"],
                        "previous_status": row["previous_status"],
                        "status": row["status"],
                    },
                )

            if not events:
                await sleep(1)
    except HTTPException:
        # 연결을 연 뒤 로그아웃하거나 세션이 만료되면 전송을 종료
        return


@tasks_router.get("", summary="작업 목록 조회")
def read_tasks(
    limit: Annotated[int, Query(ge=1, le=100, description="최대 반환 작업 수")] = 20,
    offset: Annotated[int, Query(ge=0, le=2**63 - 1, description="목록 앞에서 건너뛸 작업 수")] = 0,
) -> list[TaskSummary]:
    """
    등록 시간이 최근인 작업부터 요약 정보를 반환

    - 지정된 범위에 작업이 없으면 빈 배열을 반환
    - 결과 마크다운은 작업 상세 조회에서 확인 가능
    """
    return [
        _task_summary_from_row(task)
        for task in list_tasks(limit=limit, offset=offset)
    ]


@tasks_router.get(
        "/{task_id}",
        summary="작업 상세 조회",
        responses={404: {"description": "해당 ID의 작업을 찾을 수 없음"}},
    )
def read_task(task_id: UUID) -> TaskDetail:
    """
    작업 ID로 현재 상태와 결과를 조회

    - 작업 결과가 아직 저장되지 않았다면 `result_markdown`은 `null`
    - 승인 대기 중이면 현재 권한 요청의 범위와 사유를 함께 반환
    - 요구사항 변경 요청이 있으면 변경안과 사용자 결정을 함께 반환
    """
    task = get_task(str(task_id))

    if task is None:
        raise HTTPException(status_code=404, detail="작업을 찾을 수 없습니다.")

    detail = TaskDetail.model_validate({**task, **_extract_task_summary_fields(task)})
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


@tasks_router.get(
    "/{task_id}/plan",
    summary="PM 작업 계획 조회",
    responses={404: {"description": "PM 작업을 찾을 수 없음"}},
)
def read_command_plan(task_id: UUID) -> list[PlannedTask]:
    """부모 PM 작업 아래의 담당 역할, 초기 또는 현재 상태, 선행 작업을 반환한다."""
    plan = read_task_plan(str(task_id))
    if plan is None:
        raise HTTPException(status_code=404, detail="PM 작업을 찾을 수 없습니다.")
    return plan


@tasks_router.post(
    "/{task_id}/plan",
    status_code=201,
    summary="PM 작업 계획 등록",
    responses={
        403: {"description": "계획 등록 요청을 확인할 수 없음"},
        409: {"description": "계획을 등록할 수 있는 대기 중인 PM 작업이 아님"},
        422: {"description": "단계 또는 선행 조건이 유효하지 않음"},
        503: {"description": "에이전트 설정을 확인할 수 없음"},
    },
)
def register_command_plan(
    task_id: UUID,
    request: TaskPlanRequest,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> list[PlannedTask]:
    """검증된 계획을 하위 작업으로 저장하고 부모를 하위 작업 대기로 전환한다."""
    if action != "task-plan-create":
        raise HTTPException(status_code=403, detail="계획 등록 요청을 확인할 수 없습니다.")

    try:
        role_ids = {role.role_id for role in load_agent_settings().roles}
    except AgentSettingsError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error

    if any(step.role_id not in role_ids for step in request.steps):
        raise HTTPException(status_code=422, detail="오피스에 설정된 에이전트 역할을 지정해 주세요.")

    plan = save_task_plan(str(task_id), request)
    if plan is None:
        raise HTTPException(status_code=409, detail="계획을 등록할 수 있는 대기 중인 PM 작업이 아닙니다.")
    return plan


@tasks_router.patch(
    "/{task_id}/permission-requests/{request_id}",
    status_code=204,
    summary="작업의 임시 권한 요청 결정",
    responses={
        403: {"description": "권한 결정 헤더가 없거나 올바르지 않음"},
        409: {"description": "해당 작업에 결정할 수 있는 승인 요청이 없음"},
    },
)
def decide_task_permission(
    task_id: UUID,
    request_id: UUID,
    request: TaskPermissionDecision,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> Response:
    """현재 작업에 속한 대기 요청을 승인 또는 거절한다."""
    if action != "task-permission-decision":
        raise HTTPException(status_code=403, detail="권한 결정 요청을 확인할 수 없습니다.")

    if not decide_review_permission(str(task_id), str(request_id), decision=request.decision):
        raise HTTPException(status_code=409, detail="현재 처리할 수 있는 권한 요청이 아닙니다.")

    return Response(status_code=204)


@tasks_router.patch(
    "/{task_id}/change-requests/{request_id}",
    status_code=204,
    summary="요구사항 변경안 승인 또는 거절",
    responses={
        403: {"description": "변경안 결정 헤더가 없거나 올바르지 않음"},
        409: {"description": "해당 작업에 승인 또는 거절할 변경안이 없음"},
    },
)
def decide_task_change(
    task_id: UUID,
    request_id: UUID,
    request: TaskChangeDecision,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> Response:
    """이 작업의 대기 중인 변경안을 승인 또는 거절한다."""
    if action != "task-change-decision":
        raise HTTPException(status_code=403, detail="변경안 결정 요청을 확인할 수 없습니다.")

    if not decide_requirement_change(str(task_id), str(request_id), decision=request.decision):
        raise HTTPException(status_code=409, detail="현재 결정할 수 있는 변경안이 아닙니다.")

    return Response(status_code=204)


@tasks_router.patch(
    "/{task_id}/change-requests/{request_id}/follow-up",
    status_code=204,
    summary="거절된 변경안의 후속 방향 선택",
    responses={
        403: {"description": "후속 방향 선택 헤더가 없거나 올바르지 않음"},
        409: {"description": "해당 작업에 후속 방향을 선택할 변경안이 없음"},
    },
)
def select_task_change_follow_up(
    task_id: UUID,
    request_id: UUID,
    request: TaskChangeFollowUp,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> Response:
    """거절된 변경안의 다음 방향을 저장한다."""
    if action != "task-change-follow-up":
        raise HTTPException(status_code=403, detail="후속 방향 선택 요청을 확인할 수 없습니다.")

    if not choose_change_follow_up(str(task_id), str(request_id), follow_up=request.follow_up):
        raise HTTPException(status_code=409, detail="현재 후속 방향을 선택할 수 있는 변경안이 아닙니다.")

    return Response(status_code=204)


@tasks_router.patch(
    "/{task_id}/priority",
    status_code=204,
    summary="대기 작업 우선순위 변경",
    responses={
        403: {"description": "작업 우선순위 변경 헤더가 없거나 올바르지 않음"},
        404: {"description": "해당 ID의 작업을 찾을 수 없음"},
        409: {"description": "작업이 대기 상태가 아님"},
    },
)
def change_task_priority(
    task_id: UUID,
    request: TaskPriorityUpdate,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> Response:
    """작업이 대기 상태인 동안 우선순위를 변경한다."""
    if action != "task-priority-update":
        raise HTTPException(status_code=403, detail="우선순위 변경 요청을 확인할 수 없습니다.")

    result = update_queued_task_priority(str(task_id), request.priority)
    if result == "not_found":
        raise HTTPException(status_code=404, detail="작업을 찾을 수 없습니다.")
    if result == "not_queued":
        raise HTTPException(status_code=409, detail="대기 중인 작업만 우선순위를 변경할 수 있습니다.")

    return Response(status_code=204)


def get_reviewable_repositories(
    session: Annotated[GitHubSession, Depends(require_github_session)],
) -> dict[str, AllowedRepository]:
    """
    GitHub에서 접근 가능하고 오피스에도 등록된 저장소를 반환
    """
    try:
        repositories = load_allowed_repositories()
    except (OSError, ValueError, YAMLError):
        raise HTTPException(status_code=503, detail="등록된 프로젝트 설정을 확인해 주세요.") from None


    try:
        accessible_pairs = list_user_repository_pairs(
            session.access_token,
            {repo.installation_id for repo in repositories.values()},
        )
    except httpx2.HTTPStatusError as exc:
        if exc.response.status_code == 401:
            raise HTTPException(
                status_code=401,
                detail="GitHub 계정을 다시 연결해 주세요.",
            ) from None
        raise HTTPException(
            status_code=502,
            detail="GitHub 저장소 권한을 확인할 수 없습니다.",
        ) from None
    except (httpx2.RequestError, ValueError):
        raise HTTPException(
            status_code=502,
            detail="GitHub 저장소 권한을 확인할 수 없습니다.",
        ) from None

    return {
        project_id: repo
        for project_id, repo in repositories.items()
        if (repo.installation_id, repo.repo_id) in accessible_pairs
    }


ReviewableRepositories = Annotated[
    dict[str, AllowedRepository],
    Depends(get_reviewable_repositories),
]


@tasks_router.post(
    "/commands",
    status_code=202,
    summary="에이전트 명령 등록",
    responses={
        403: {"description": "명령 등록 요청을 확인할 수 없음"},
        404: {"description": "접근 가능한 프로젝트를 찾을 수 없음"},
        422: {"description": "명령 또는 역할 지정이 올바르지 않음"},
        502: {"description": "GitHub 저장소 권한을 확인할 수 없음"},
        503: {"description": "에이전트 또는 프로젝트 설정을 확인할 수 없음"},
    },
)
def register_command(
    request: CommandRequest,
    session: Annotated[GitHubSession, Depends(require_github_session)],
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> TaskSummary:
    """지정한 역할에 전달할 명령이나 PM이 계획할 목표를 대기 작업으로 저장한다."""
    if action != "task-command-create":
        raise HTTPException(status_code=403, detail="명령 등록 요청을 확인할 수 없습니다.")

    instruction = request.instruction
    role_id = "developer" if request.role_id == "dev" else request.role_id
    first_word, *remainder = instruction.split(maxsplit=1)
    if first_word.startswith("@"):
        mentioned_role = first_word[1:]
        if mentioned_role == "dev":
            mentioned_role = "developer"
        if role_id is not None and role_id != mentioned_role:
            raise HTTPException(status_code=422, detail="선택한 역할과 명령에 지정한 역할이 다릅니다.")
        if not remainder:
            raise HTTPException(status_code=422, detail="역할 뒤에 전달할 명령을 입력해 주세요.")
        role_id = mentioned_role
        instruction = remainder[0]

    routing_mode = request.routing_mode or ("orchestrated" if role_id is None else "direct")
    if routing_mode == "orchestrated":
        if role_id not in (None, "pm"):
            raise HTTPException(status_code=422, detail="자동 계획은 PM 역할에만 요청할 수 있습니다.")
        role_id = "pm"
    elif role_id is None:
        raise HTTPException(status_code=422, detail="직접 명령을 받을 역할을 지정해 주세요.")

    try:
        agents = load_agent_settings()
    except AgentSettingsError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error

    if all(role.role_id != role_id for role in agents.roles):
        raise HTTPException(status_code=422, detail="오피스에 설정된 에이전트 역할을 지정해 주세요.")

    target_repo_id = None
    if request.project_id is not None:
        repository = get_reviewable_repositories(session).get(request.project_id)
        if repository is None:
            raise HTTPException(status_code=404, detail="접근 가능한 프로젝트를 찾을 수 없습니다.")
        target_repo_id = repository.repo_id

    task_id = create_command_task(
        role_id=role_id,
        routing_mode=routing_mode,
        instruction=instruction,
        target_repo_id=target_repo_id,
        permission_mode=request.permission_mode,
    )
    return TaskSummary(task_id=UUID(task_id), target_repo_id=target_repo_id, status="queued")


@projects_router.get("", summary="리뷰 대상 프로젝트 목록 조회")
def read_projects(repositories: ReviewableRepositories) -> list[ProjectSummary]:
    """
    허용 목록의 프로젝트 ID를 이름순으로 반환
    """
    return [
        ProjectSummary(project_id=project_id)
        for project_id in sorted(repositories)
    ]


@projects_router.get(
    "/{project_id}/pulls",
    summary="프로젝트의 열린 PR 목록 조회",
    responses={
        404: {"description": "등록된 프로젝트를 찾을 수 없음"},
        502: {"description": "GitHub에서 PR 목록을 확인할 수 없음"},
    },
)
def read_project_pulls(
    project_id: str,
    repositories: ReviewableRepositories,
) -> list[PullRequestSummary]:
    """
    선택한 프로젝트의 열린 PR 번호와 제목을 최대 20개 반환
    """
    repository = repositories.get(project_id)
    if repository is None:
        raise HTTPException(status_code=404, detail="리뷰 가능한 프로젝트를 찾을 수 없습니다.")
    
    try:
        return list_open_pull_requests(repository)
    except httpx2.HTTPError:
        raise HTTPException(
            status_code=502,
            detail="GitHub에서 PR 목록을 확인할 수 없습니다.",
        ) from None


@projects_router.post(
    "/{project_id}/reviews",
    status_code=202,
    summary="PR 리뷰 요청 등록",
    responses={
        401: {"description": "GitHub 세션이 없거나 유효하지 않음"},
        403: {"description": "관리자 권한이 없음"},
        404: {"description": "프로젝트 또는 PR을 찾을 수 없음"},
        502: {"description": "GitHub에서 PR을 확인할 수 없음"},
        503: {"description": "Access 인증을 처리할 수 없음"},
    },
)
def register_review(
    project_id: str,
    request: ReviewRequest,
    repositories: ReviewableRepositories,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> ReviewAccepted:
    """
    허용된 프로젝트의 PR을 확인하고 대기 작업으로 등록
    """
    if action != "review-create":
        raise HTTPException(status_code=403, detail="리뷰 등록 요청을 확인할 수 없습니다.")

    repository = repositories.get(project_id)
    if repository is None:
        raise HTTPException(status_code=404, detail="리뷰 가능한 프로젝트를 찾을 수 없습니다.")

    try:
        exists = pull_request_exists(repository, request.pull_number)
    except httpx2.HTTPError:
        raise HTTPException(
            status_code=502,
            detail="GitHub에서 PR을 확인할 수 없습니다.",
        ) from None

    if not exists:
        raise HTTPException(status_code=404, detail="해당 PR을 찾을 수 없습니다.")

    task_id = create_review_task(
        repository.repo_id, request.pull_number, permission_mode=request.permission_mode
    )

    return ReviewAccepted(task_id=UUID(task_id))


_MANUAL_PUBLISH_ERRORS: dict[str, tuple[int, str]] = {
    "github_publish_permission_denied": (403, "GitHub App에 리뷰 게시 권한이 없습니다."),
    "github_publish_pr_changed": (409, "리뷰 이후 PR이 닫혔거나 커밋이 변경되었습니다."),
    "github_publish_visibility": (409, "저장소 공개 범위를 확인할 수 없어 GitHub 게시를 중단했습니다."),
    "github_publish_unconfirmed": (502, "GitHub에서 게시 결과를 확인하지 못했습니다. PR에서 게시 여부를 확인해 주세요."),
    "github_publish_failed": (502, "GitHub에 리뷰를 게시하지 못했습니다."),
}


@tasks_router.post(
    "/{task_id}/review-publication",
    summary="완료된 내부 PR 리뷰 보고서를 GitHub PR에 수동 게시",
    responses={
        403: {"description": "게시 요청 헤더가 없거나 저장소 게시 권한이 없음"},
        404: {"description": "게시할 PR 리뷰 작업을 찾을 수 없음"},
        409: {"description": "아직 완료되지 않았거나 이미 게시됨, 또는 PR 커밋이 변경됨"},
        502: {"description": "GitHub API 통신 오류로 게시를 완료하지 못함"},
    },
)
async def publish_task_review(
    task_id: UUID,
    repositories: ReviewableRepositories,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> ReviewPublication:
    """관리자가 검토한 완료 PR 리뷰 보고서를 해당 GitHub PR 댓글로 게시한다."""
    if action != "task-review-publish":
        raise HTTPException(status_code=403, detail="리뷰 게시 요청을 확인할 수 없습니다.")

    target = read_manual_publication_target(str(task_id))
    if target is None or target.pull_number is None:
        raise HTTPException(status_code=404, detail="게시할 PR 리뷰 작업을 찾을 수 없습니다.")
    if target.status != "completed" or not target.result_markdown:
        raise HTTPException(status_code=409, detail="완료된 PR 리뷰 보고서만 GitHub에 게시할 수 있습니다.")
    if target.github_url is not None:
        raise HTTPException(status_code=409, detail="이미 GitHub PR에 게시된 리뷰입니다.")

    repository = next(
        (repo for repo in repositories.values() if repo.repo_id == target.target_repo_id),
        None,
    )
    if repository is None:
        raise HTTPException(status_code=403, detail="이 저장소에 리뷰를 게시할 권한이 없습니다.")
    if target.installation_id is not None and target.installation_id != repository.installation_id:
        raise HTTPException(status_code=409, detail="리뷰에 저장된 App 설치가 현재 프로젝트 설정과 일치하지 않습니다.")

    if target.base_sha and target.head_sha:
        base_sha, head_sha = target.base_sha, target.head_sha
    else:
        extracted = extract_report_commit_shas(target.result_markdown)
        if extracted is None:
            raise HTTPException(status_code=409, detail="리뷰 대상 커밋 정보를 확인할 수 없어 GitHub에 게시할 수 없습니다.")
        base_sha, head_sha = extracted

    execution = reserve_manual_external_execution(
        str(task_id),
        target_repo_id=repository.repo_id,
        action="github.publish_pull_request_review",
        operation_key=str(task_id),
    )
    if execution is None:
        raise HTTPException(status_code=409, detail="현재 PR 리뷰를 게시할 수 없는 상태입니다.")

    publication_mode = target.mode or repository.review_publish_mode
    try:
        github_url = await run_in_threadpool(
            publish_review_report,
            task_id=str(task_id),
            project_id=repository.project_id,
            pull_number=target.pull_number,
            target_repo_id=repository.repo_id,
            installation_id=repository.installation_id,
            base_sha=base_sha,
            head_sha=head_sha,
            report_markdown=target.result_markdown,
            execution=execution,
            allow_public=True,
        )
    except GitHubReviewPublicationError as error:
        save_manual_review_publication_result(
            str(task_id),
            mode=publication_mode,
            installation_id=repository.installation_id,
            base_sha=base_sha,
            head_sha=head_sha,
            error_code=error.code,
        )
        status_code, detail = _MANUAL_PUBLISH_ERRORS.get(
            error.code,
            (502, "GitHub에 리뷰를 게시하지 못했습니다."),
        )
        raise HTTPException(status_code=status_code, detail=detail) from None

    saved = save_manual_review_publication_result(
        str(task_id),
        mode=publication_mode,
        installation_id=repository.installation_id,
        base_sha=base_sha,
        head_sha=head_sha,
        github_url=github_url,
    )
    return ReviewPublication(
        mode=saved["mode"],
        github_url=saved["github_url"],
        error_code=saved["error_code"],
    )


app.include_router(tasks_router)
app.include_router(research_schedules_router)
app.include_router(projects_router)
app.include_router(provider_settings_router)
app.include_router(operations_router)
app.include_router(github_auth_router)
app.include_router(github_webhook_router)
