"""작업 조회·명령 등록·PM 계획·권한/변경안 결정·PR 리뷰 수동 게시 API 라우터 모듈"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from fastapi.concurrency import run_in_threadpool

from app.modules.agents.agent_settings import AgentSettingsError, load_agent_settings
from app.modules.auth.github_auth import GitHubSession, require_github_session
from app.infrastructure.github.github_review_publisher import GitHubReviewPublicationError
from app.core.operational_log import log_event
from app.modules.projects.projects_router import ReviewableRepositories, get_reviewable_repositories
from app.tasks.change_request_repository import (
    choose_change_follow_up,
    decide_requirement_change,
)
from app.tasks.external_execution_repository import reserve_manual_external_execution
from app.tasks.permission_repository import decide_review_permission
from app.tasks.plan_repository import PlannedTask, TaskPlanRequest, read_task_plan, save_task_plan
from app.tasks.review_publication_repository import (
    extract_report_commit_shas,
    publish_review_report,
    read_manual_publication_target,
    save_manual_review_publication_result,
)
from app.modules.tasks.task_query_repository import get_task, list_tasks
from app.modules.tasks.task_repository import (
    create_command_task,
    update_queued_task_priority,
)
from app.modules.tasks.task_schemas import (
    CommandRequest,
    PendingPermissionRequest,
    RequirementChangeRequest,
    ReviewPublication,
    TaskChangeDecision,
    TaskChangeFollowUp,
    TaskCommand,
    TaskDetail,
    TaskPermissionDecision,
    TaskPriorityUpdate,
    TaskSummary,
    _extract_task_summary_fields,
    _task_summary_from_row,
    parse_task_search_trace,
)


tasks_router = APIRouter(
    prefix="/api/tasks",
    dependencies=[Depends(require_github_session)],
    responses={
        401: {"description": "GitHub 세션이 없거나 유효하지 않음"},
    },
)

_MANUAL_PUBLISH_ERRORS: dict[str, tuple[int, str]] = {
    "github_publish_permission_denied": (403, "GitHub App에 리뷰 게시 권한이 없습니다."),
    "github_publish_pr_changed": (409, "리뷰 이후 PR이 닫혔거나 커밋이 변경되었습니다."),
    "github_publish_visibility": (409, "저장소 공개 범위를 확인할 수 없어 GitHub 게시를 중단했습니다."),
    "github_publish_unconfirmed": (502, "GitHub에서 게시 결과를 확인하지 못했습니다. PR에서 게시 여부를 확인해 주세요."),
    "github_publish_failed": (502, "GitHub에 리뷰를 게시하지 못했습니다."),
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
    """작업 ID로 현재 상태·결과·승인/변경 요청 상세 정보 조회

    - 작업 결과가 아직 저장되지 않았다면 `result_markdown`은 `null`
    - 승인 대기 중이면 현재 권한 요청의 범위와 사유를 함께 반환
    - 요구사항 변경 요청이 있으면 변경안과 사용자 결정을 함께 반환
    """
    task = get_task(str(task_id))

    if task is None:
        raise HTTPException(status_code=404, detail="작업을 찾을 수 없습니다.")

    detail = TaskDetail.model_validate({**task, **_extract_task_summary_fields(task)})
    detail.search_trace = parse_task_search_trace(task["search_trace_json"])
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
    """부모 PM 작업 하위 단계의 담당 역할·상태·선행 작업 목록 조회"""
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
    """검증된 계획을 하위 작업으로 저장하고 부모 작업을 하위 작업 대기로 전환"""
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
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> Response:
    """작업에 속한 대기 중인 임시 권한 요청 승인 또는 거절 처리"""
    if action != "task-permission-decision":
        raise HTTPException(status_code=403, detail="권한 결정 요청을 확인할 수 없습니다.")

    if not decide_review_permission(str(task_id), str(request_id), decision=request.decision):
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

    result = update_queued_task_priority(str(task_id), request.priority)
    if result == "not_found":
        raise HTTPException(status_code=404, detail="작업을 찾을 수 없습니다.")
    if result == "not_queued":
        raise HTTPException(status_code=409, detail="대기 중인 작업만 우선순위를 변경할 수 있습니다.")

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

    instruction = request.instruction
    # `@dev` 별칭은 내부 역할 ID `developer`로 정규화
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
        web_search_mode=request.web_search_mode,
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

    # 마이그레이션 이전 보고서는 DB에 커밋 SHA가 없어 본문 메타데이터에서 추출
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
        log_event(
            "manual_review_publish_failed",
            task_id=str(task_id),
            project_id=repository.project_id,
            pull_number=target.pull_number,
            service="github",
            operation="manual_publish",
            publication_error=error.code,
            http_status=status_code,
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
    log_event(
        "manual_review_published",
        task_id=str(task_id),
        project_id=repository.project_id,
        pull_number=target.pull_number,
        service="github",
        operation="manual_publish",
        status=saved["mode"],
    )
    return ReviewPublication(
        mode=saved["mode"],
        github_url=saved["github_url"],
        error_code=saved["error_code"],
    )
