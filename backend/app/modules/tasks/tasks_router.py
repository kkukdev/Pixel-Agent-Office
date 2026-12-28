"""작업 조회·명령 등록·PM 계획·권한/변경안 결정·PR 리뷰 수동 게시 API 라우터 모듈"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from fastapi.concurrency import run_in_threadpool

from app.modules.agents.agent_settings import AgentSettingsError, load_agent_settings
from app.modules.auth.github_auth import GitHubSession, require_github_session
from app.core.operational_log import log_event
from app.modules.projects.projects_router import ReviewableRepositories, get_reviewable_repositories
from app.modules.permissions.change_request_repository import (
    choose_change_follow_up,
    decide_requirement_change,
)
from app.modules.permissions.permission_repository import decide_review_permission, runner_request_repo
from app.modules.orchestration.plan_repository import (
    PlannedTask, PlanProjectAccessError, TaskPlanRequest, advance_task_plan, save_task_plan,
)
from app.modules.orchestration.snapshot_qa_router import snapshot_qa_router
from app.modules.runtimes.runtime_profiles import RuntimeProfileError
from app.modules.reviews import publication_service
from app.modules.tasks import service
from app.modules.tasks.task_schemas import (
    CommandRequest,
    ReviewPublication,
    TaskChangeDecision,
    TaskChangeFollowUp,
    TaskDetail,
    TaskPermissionDecision,
    TaskPriorityUpdate,
    TaskSummary,
)


tasks_router = APIRouter(
    prefix="/api/tasks",
    dependencies=[Depends(require_github_session)],
    responses={
        401: {"description": "GitHub 세션이 없거나 유효하지 않음"},
    },
)
tasks_router.include_router(snapshot_qa_router)

_MANUAL_PUBLISH_ERRORS: dict[str, tuple[int, str]] = {
    "github_publish_permission_denied": (403, "GitHub App에 리뷰 게시 권한이 없습니다."),
    "github_publish_pr_changed": (409, "리뷰 이후 PR이 닫혔거나 커밋이 변경되었습니다."),
    "github_publish_visibility": (409, "저장소 공개 범위를 확인할 수 없어 GitHub 게시를 중단했습니다."),
    "github_publish_unconfirmed": (502, "GitHub에서 게시 결과를 확인하지 못했습니다. PR에서 게시 여부를 확인해 주세요."),
    "github_publish_failed": (502, "GitHub에 리뷰를 게시하지 못했습니다."),
}


_MANUAL_PUBLISH_REJECTIONS: dict[publication_service.ManualPublicationRejection, int] = {
    "missing_task": 404,
    "incomplete": 409,
    "already_published": 409,
    "repository_forbidden": 403,
    "installation_changed": 409,
    "commits_missing": 409,
    "reservation_unavailable": 409,
}


@tasks_router.get("", summary="작업 목록 조회")
def read_tasks(
    limit: Annotated[int, Query(ge=1, le=100, description="최대 반환 작업 수")] = 20,
    offset: Annotated[int, Query(ge=0, le=2**63 - 1, description="목록 앞에서 건너뛸 작업 수")] = 0,
) -> list[TaskSummary]:
    """등록 시간이 최근인 작업부터 요약 목록 반환

    - 지정된 범위에 작업이 없으면 빈 배열 반환
    - 결과 마크다운은 작업 상세 조회에서 확인 가능
    """
    return service.get_task_summaries(limit=limit, offset=offset)


@tasks_router.get(
    "/{task_id}",
    summary="작업 상세 조회",
    responses={404: {"description": "해당 ID의 작업을 찾을 수 없음"}},
)
def read_task(task_id: UUID) -> TaskDetail:
    """작업 ID로 현재 상태·결과·승인/변경 요청 상세 정보 조회

    - 작업 결과가 아직 저장되지 않았다면 `result_markdown`은 `null`
    - 승인 대기 중이면 현재 권한 요청의 범위와 사유를 함께 반환
    - 요구사항 변경 요청이 있으면 변경안과 사용자 결정을 함께 반환
    """
    try:
        return service.get_task_detail(str(task_id))
    except service.TaskNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from None


@tasks_router.get(
    "/{task_id}/plan",
    summary="PM 작업 계획 조회",
    responses={404: {"description": "PM 작업을 찾을 수 없음"}},
)
def read_command_plan(task_id: UUID) -> list[PlannedTask]:
    """부모 PM 작업 하위 단계의 담당 역할·상태·선행 작업 목록 조회"""
    try:
        return service.get_command_plan(str(task_id))
    except service.TaskNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from None


@tasks_router.post(
    "/{task_id}/plan",
    status_code=201,
    summary="PM 작업 계획 등록",
    responses={
        403: {"description": "계획 등록 요청을 확인할 수 없거나 고정 프로젝트 접근 권한 없음"},
        409: {"description": "계획을 등록할 수 있는 대기 중인 PM 작업이 아님"},
        422: {"description": "단계 또는 선행 조건이 유효하지 않음"},
        503: {"description": "에이전트 설정을 확인할 수 없음"},
    },
)
def register_command_plan(
    task_id: UUID,
    request: TaskPlanRequest,
    session: Annotated[GitHubSession, Depends(require_github_session)],
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> list[PlannedTask]:
    """검증된 계획을 하위 작업으로 저장하고 부모 작업을 하위 작업 대기로 전환"""
    if action != "task-plan-create":
        raise HTTPException(status_code=403, detail="계획 등록 요청을 확인할 수 없습니다.")

    try:
        role_ids = {role.role_id for role in load_agent_settings().roles}
    except AgentSettingsError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error

    if any(step.role_id not in role_ids for step in request.steps):
        raise HTTPException(status_code=422, detail="오피스에 설정된 에이전트 역할을 지정해 주세요.")

    try:
        plan = save_task_plan(
            str(task_id), request, authorize_project=lambda project_id: project_id in get_reviewable_repositories(session),
        )
    except PlanProjectAccessError as error:
        raise HTTPException(status_code=403, detail=str(error)) from None
    except RuntimeProfileError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    if plan is None:
        raise HTTPException(status_code=409, detail="계획을 등록할 수 있는 대기 중인 PM 작업이 아닙니다.")
    log_event("task_plan_created", task_id=str(task_id), role_id="pm", status="waiting_children")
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
    session: Annotated[GitHubSession, Depends(require_github_session)],
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> Response:
    """작업에 속한 대기 중인 임시 권한 요청 승인 또는 거절 처리"""
    if action != "task-permission-decision":
        raise HTTPException(status_code=403, detail="권한 결정 요청을 확인할 수 없습니다.")

    runner_repo_id = runner_request_repo(str(task_id), str(request_id))
    if runner_repo_id is not None and not any(
        repository.repo_id == runner_repo_id for repository in get_reviewable_repositories(session).values()
    ):
        raise HTTPException(status_code=404, detail="접근 가능한 작업 권한 요청이 아닙니다.")
    if not decide_review_permission(
        str(task_id), str(request_id), decision=request.decision,
        runner_repo_id=runner_repo_id, on_runner_denied=advance_task_plan,
    ):
        raise HTTPException(status_code=409, detail="현재 처리할 수 있는 권한 요청이 아닙니다.")

    log_event("permission_request_decided", task_id=str(task_id), status=request.decision)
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
    """작업에 속한 대기 중인 요구사항 변경안 승인 또는 거절 처리"""
    if action != "task-change-decision":
        raise HTTPException(status_code=403, detail="변경안 결정 요청을 확인할 수 없습니다.")

    if not decide_requirement_change(str(task_id), str(request_id), decision=request.decision):
        raise HTTPException(status_code=409, detail="현재 결정할 수 있는 변경안이 아닙니다.")

    log_event("change_request_decided", task_id=str(task_id), status=request.decision)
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
    """거절된 요구사항 변경안의 후속 진행 방향 저장"""
    if action != "task-change-follow-up":
        raise HTTPException(status_code=403, detail="후속 방향 선택 요청을 확인할 수 없습니다.")

    if not choose_change_follow_up(str(task_id), str(request_id), follow_up=request.follow_up):
        raise HTTPException(status_code=409, detail="현재 후속 방향을 선택할 수 있는 변경안이 아닙니다.")

    log_event("change_follow_up_selected", task_id=str(task_id), status=request.follow_up)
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
    """대기 상태인 작업의 실행 우선순위 갱신"""
    if action != "task-priority-update":
        raise HTTPException(status_code=403, detail="우선순위 변경 요청을 확인할 수 없습니다.")

    try:
        service.set_task_priority(str(task_id), request.priority)
    except service.TaskNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from None
    except service.TaskPriorityConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from None

    log_event("task_priority_updated", task_id=str(task_id), status="queued")
    return Response(status_code=204)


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
    """지정 역할 명령 또는 PM 자동 계획 목표를 대기 작업으로 등록"""
    if action != "task-command-create":
        raise HTTPException(status_code=403, detail="명령 등록 요청을 확인할 수 없습니다.")

    try:
        return service.enqueue_command(
            request,
            load_reviewable_repositories=lambda: get_reviewable_repositories(session),
        )
    except service.InvalidCommandError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    except AgentSettingsError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except service.CommandProjectNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from None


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
    """완료된 내부 PR 리뷰 보고서를 해당 GitHub PR 댓글로 수동 게시"""
    if action != "task-review-publish":
        raise HTTPException(status_code=403, detail="리뷰 게시 요청을 확인할 수 없습니다.")

    try:
        saved = await run_in_threadpool(publication_service.publish_manual_review, str(task_id), repositories)
    except publication_service.ManualPublicationRejected as error:
        raise HTTPException(status_code=_MANUAL_PUBLISH_REJECTIONS[error.reason], detail=str(error)) from None
    except publication_service.ManualPublicationFailed as error:
        status_code, detail = _MANUAL_PUBLISH_ERRORS.get(error.code, (502, "GitHub에 리뷰를 게시하지 못했습니다."))
        log_event(
            "manual_review_publish_failed",
            task_id=str(task_id),
            project_id=error.project_id,
            pull_number=error.pull_number,
            service="github",
            operation="manual_publish",
            publication_error=error.code,
            http_status=status_code,
        )
        raise HTTPException(status_code=status_code, detail=detail) from None

    return ReviewPublication(
        mode=saved["mode"],
        github_url=saved["github_url"],
        error_code=saved["error_code"],
    )
