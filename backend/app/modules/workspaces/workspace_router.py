"""인증된 프로젝트 작업의 고정 checkout 및 봉인 스냅샷 읽기 API"""

from asyncio import sleep
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from time import monotonic
from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.sse import EventSourceResponse, ServerSentEvent
from sqlalchemy import text

from app.core import database
from app.infrastructure.github.github_checkout import CheckoutSourceError, fetch_checkout
from app.modules.auth.github_auth import require_github_session
from app.modules.previews.approval import PreviewApprovalRequest, PreviewBuildApproval, issue_preview_approval
from app.modules.previews.entry import PreviewPanelState, load_preview_entry, matches_current_preview
from app.modules.previews.lifecycle import PreviewConflict, PreviewRun, read_job_for_repository, start_run, stop_run
from app.modules.previews.manager_router import manager_token
from app.modules.projects.projects_router import ReviewableRepositories, get_reviewable_repositories
from app.modules.projects.repository_settings import AllowedRepository
from app.modules.runtimes.contracts import ProfileId, RuntimeCommandChoice, RuntimeWorkspace
from app.modules.runtimes.runtime_profiles import RuntimeProfileSettings, load_runtime_profiles, require_project_snapshot
from app.modules.workspaces.checkout_archive import UnsafeCheckout
from app.modules.workspaces.workspace_read import (
    WorkspaceContentLimit, WorkspaceFileDiff, WorkspaceTextFile, WorkspaceTree, WorkspaceUnsupportedText,
    read_workspace_diff, read_workspace_file, read_workspace_tree,
)
from app.modules.workspaces.workspace_store import (
    ContentSha, WorkspaceConflict, WorkspaceOwner, WorkspaceSnapshot, prepare_workspace_snapshot,
    read_workspace_manifest, read_workspace_snapshot,
)


workspace_router = APIRouter(prefix="/api/projects/{project_id}/workspaces")
FilePathQuery = Annotated[str, Query(min_length=1, max_length=240, description="스냅샷의 상대 파일 경로")]
TreePathQuery = Annotated[str, Query(max_length=240, description="스냅샷의 상대 디렉터리 경로")]
READ_ERRORS = {
    401: {"description": "로그인 필요"},
    404: {"description": "접근 가능한 작업·스냅샷·경로 없음"},
    409: {"description": "스냅샷 승인·소유권·체크섬 불일치"},
}
TEXT_ERRORS = {
    **READ_ERRORS, 413: {"description": "파일 또는 비교 응답 한도 초과"},
    415: {"description": "지원하지 않는 텍스트 파일"},
}
EVENT_WINDOW_SECONDS = 30
EVENT_POLL_SECONDS = 2


def _resolve_owner(
    repository: AllowedRepository, task_id: UUID, *, read_policy: RuntimeProfileSettings | None = None,
) -> WorkspaceOwner:
    """작업이 접수할 때 고정한 프로젝트·저장소·스냅샷과 현행 승인 설정 대조"""
    with database.engine.connect() as connection:
        row = connection.execute(text("""
            SELECT task.target_repo_id, choice.choice_json, plan.project_id, plan.workspace_id, plan.snapshot_sha
            FROM tasks AS task
            LEFT JOIN task_runtime_choices AS choice ON choice.task_id = task.task_id
            LEFT JOIN pm_plan_snapshots AS plan ON plan.parent_task_id = task.task_id
            WHERE task.task_id = :task_id
        """), {"task_id": str(task_id)}).one_or_none()
    if row is None or row.target_repo_id != repository.repo_id:
        raise HTTPException(status_code=404, detail="접근 가능한 작업공간 대상을 찾을 수 없습니다.")
    if row.project_id is not None:
        pinned_project = row.project_id
        pinned = RuntimeWorkspace(workspace_id=row.workspace_id, snapshot_sha=row.snapshot_sha)
    elif row.choice_json is not None:
        choice = RuntimeCommandChoice.model_validate_json(row.choice_json)
        pinned_project, pinned = choice.project_id, choice.workspace
    else:
        raise WorkspaceConflict("접수 시 읽기 스냅샷을 고정한 작업이 필요합니다.")
    if pinned_project != repository.project_id or pinned is None:
        raise WorkspaceConflict("요청한 프로젝트·작업에 고정된 스냅샷이 없습니다.")
    settings = read_policy if read_policy is not None else load_runtime_profiles()
    approved = require_project_snapshot(settings, repository.project_id)
    historical = (
        read_policy is not None and pinned.workspace_id == approved.workspace_id
        and pinned.snapshot_sha in settings.projects[repository.project_id].workspace_read_history
    )
    if len(pinned.snapshot_sha) != 40 or (pinned != approved and not historical):
        raise WorkspaceConflict("현재 승인된 40자리 커밋 SHA와 작업의 고정 스냅샷을 확인해 주세요.")
    return WorkspaceOwner(
        project_id=repository.project_id, task_id=str(task_id), repo_id=repository.repo_id,
        installation_id=repository.installation_id, workspace_id=pinned.workspace_id, base_sha=pinned.snapshot_sha,
    )


def _approved_repository(project_id: str, repositories: ReviewableRepositories) -> AllowedRepository:
    """관리 세션의 설치·허용 목록 교집합에서 checkout이 활성화된 저장소만 수용"""
    repository = repositories.get(project_id)
    if repository is None or not repository.workspace_checkout:
        raise HTTPException(status_code=404, detail="checkout이 승인된 프로젝트를 찾을 수 없습니다.")
    return repository


@workspace_router.post("/{task_id}", summary="승인된 작업의 읽기 전용 스냅샷 생성")
def create_workspace(
    project_id: ProfileId, task_id: UUID, repositories: ReviewableRepositories, response: Response,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> WorkspaceSnapshot:
    """작업에 고정한 커밋의 파일을 한 번 수집하며 성공한 재호출은 기존 스냅샷 반환"""
    if action != "workspace-checkout":
        raise HTTPException(status_code=403, detail="작업공간 생성 승인을 확인할 수 없습니다.")
    repository = _approved_repository(project_id, repositories)
    try:
        owner = _resolve_owner(repository, task_id)
        snapshot = prepare_workspace_snapshot(owner, lambda: fetch_checkout(repository, owner.base_sha))
    except WorkspaceConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from None
    except UnsafeCheckout as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    except CheckoutSourceError:
        raise HTTPException(status_code=502, detail="저장소의 읽기 권한 또는 고정 커밋 다운로드를 확인해 주세요.") from None
    except (OSError, ValueError):
        raise HTTPException(status_code=503, detail="작업공간 설정 또는 저장소 상태를 확인해 주세요.") from None
    response.headers["Cache-Control"] = "no-store"
    return snapshot


@workspace_router.get("/{task_id}", summary="승인된 작업의 봉인된 스냅샷 조회")
def read_workspace(
    project_id: ProfileId, task_id: UUID, repositories: ReviewableRepositories, response: Response,
) -> WorkspaceSnapshot:
    """호스트 경로나 파일 본문을 공개하지 않고 작업과 스냅샷 체크섬만 반환"""
    repository = _approved_repository(project_id, repositories)
    try:
        snapshot = read_workspace_snapshot(_resolve_owner(repository, task_id))
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="봉인된 작업 스냅샷을 찾을 수 없습니다.") from None
    except WorkspaceConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from None
    except (OSError, ValueError):
        raise HTTPException(status_code=503, detail="작업공간 설정 또는 저장소 상태를 확인해 주세요.") from None
    response.headers["Cache-Control"] = "no-store"
    return snapshot


@workspace_router.post("/{task_id}/preview/approval", summary="현재 봉인 스냅샷의 정적 Preview 빌드 승인")
def approve_preview_build(
    project_id: ProfileId, task_id: UUID, request: PreviewApprovalRequest,
    repositories: ReviewableRepositories, response: Response,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> PreviewBuildApproval:
    """운영 호스트가 전달할 승인 자료만 발급하고 서버에서는 빌드를 시작하지 않음"""
    if action != "preview-build-approve":
        raise HTTPException(status_code=403, detail="Preview 빌드 승인을 확인할 수 없습니다.")
    return _preview_approval(project_id, task_id, request, repositories, response)


def _preview_approval(
    project_id: str, task_id: UUID, request: PreviewApprovalRequest,
    repositories: ReviewableRepositories, response: Response,
) -> PreviewBuildApproval:
    """단건 빌드와 수명주기 요청에 동일한 현재 봉인본 승인 조건 적용"""
    with _read_scope(project_id, repositories, response) as (repository, _):
        if repository.preview_builder_image_id is None:
            raise HTTPException(status_code=404, detail="정적 Preview 빌드가 승인된 프로젝트가 아닙니다.")
        # 빌드 승인은 현재 고정 커밋에 한정하고 탐색용 이전 커밋 허용 목록은 적용하지 않음
        snapshot = read_workspace_snapshot(_resolve_owner(repository, task_id))
        if snapshot.content_sha256 != request.content_sha256:
            raise WorkspaceConflict("빌드 승인에 지정한 봉인 체크섬이 일치하지 않습니다.")
        return issue_preview_approval(snapshot, repository.preview_builder_image_id)


@contextmanager
def _read_scope(
    project_id: str, repositories: ReviewableRepositories, response: Response | None = None,
) -> Iterator[tuple[AllowedRepository, RuntimeProfileSettings]]:
    """Explorer 읽기 요청의 공통 권한·오류·캐시 정책 적용"""
    repository = _approved_repository(project_id, repositories)
    try:
        yield repository, load_runtime_profiles()
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="읽을 수 있는 스냅샷 또는 경로를 찾을 수 없습니다.") from None
    except WorkspaceConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from None
    except WorkspaceContentLimit as error:
        raise HTTPException(status_code=413, detail=str(error)) from None
    except WorkspaceUnsupportedText as error:
        raise HTTPException(status_code=415, detail=str(error)) from None
    except UnsafeCheckout as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    except (OSError, ValueError):
        raise HTTPException(status_code=503, detail="작업공간 설정 또는 저장소 상태를 확인해 주세요.") from None
    if response is not None:
        response.headers["Cache-Control"] = "no-store"


@workspace_router.post("/{task_id}/preview/runs", summary="Preview 시작 또는 동일 스냅샷 재빌드 예약")
def schedule_preview(
    project_id: ProfileId, task_id: UUID, request: PreviewApprovalRequest, repositories: ReviewableRepositories,
    response: Response, previous_run_id: UUID | None = None,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> PreviewRun:
    """승인된 현재 봉인 SHA와 이미지에 한정해 새 실행 또는 재빌드 등록"""
    if action != ("preview-rebuild" if previous_run_id else "preview-start"):
        raise HTTPException(status_code=403, detail="Preview 실행 승인을 확인할 수 없습니다.")
    approval = _preview_approval(project_id, task_id, request, repositories, response)
    if manager_token() is None:
        raise HTTPException(status_code=503, detail="Preview Manager 연결 설정을 확인해 주세요.")
    with _preview_repository_scope(project_id, repositories, response):
        with database.engine.begin() as connection:
            return start_run(connection, approval, str(previous_run_id) if previous_run_id else None)


@workspace_router.get("/{task_id}/preview/runs", summary="작업의 최신 Preview 실행 상태 조회")
def read_preview(
    project_id: ProfileId, task_id: UUID, repositories: ReviewableRepositories, response: Response, run_id: UUID | None = None,
) -> PreviewRun:
    """작업 범위에서 최신 또는 지정 Preview 실행의 빌드와 health 상태 반환"""
    with _preview_repository_scope(project_id, repositories, response) as repository:
        with database.engine.begin() as connection:
            return read_job_for_repository(connection, task_id=str(task_id), project_id=project_id,
                                           repo_id=repository.repo_id, installation_id=repository.installation_id,
                                           run_id=str(run_id) if run_id else None).run


@workspace_router.get("/{task_id}/preview", summary="선택한 스냅샷의 Preview 제어와 진입 주소")
def preview_panel(
    project_id: ProfileId, task_id: UUID, content_sha256: ContentSha, repositories: ReviewableRepositories, response: Response,
) -> PreviewPanelState:
    """관리 세션의 현재 스냅샷에만 시작과 새 탭 링크 제공"""
    with _preview_repository_scope(project_id, repositories, response) as repository:
        with database.engine.begin() as connection:
            try:
                job = read_job_for_repository(connection, task_id=str(task_id), project_id=project_id,
                                              repo_id=repository.repo_id, installation_id=repository.installation_id)
            except LookupError:
                job = None
        can_start = False
        if manager_token() and repository.workspace_checkout and repository.preview_builder_image_id:
            try:
                owner = _resolve_owner(repository, task_id)
                can_start = read_workspace_manifest(owner).content_sha256 == content_sha256
            except (HTTPException, OSError, ValueError):
                pass  # 이전 봉인본의 실행 상태와 중지 기능은 계속 제공
        entry = load_preview_entry()
        url = None
        if can_start and entry and job and job.run.status == "ready" and job.run.content_sha256 == content_sha256:
            if matches_current_preview(job, repository):
                url = f"https://{entry.host(job.run.run_id)}/"
        return PreviewPanelState(can_start=can_start, run=job.run if job else None, open_url=url)


@workspace_router.post("/{task_id}/preview/runs/{run_id}/stop", summary="Preview 중지 요청")
def stop_preview(
    project_id: ProfileId, task_id: UUID, run_id: UUID, repositories: ReviewableRepositories, response: Response,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> PreviewRun:
    """동일 작업 실행의 중지 요청을 기록하고 호스트 정리 확인까지 대기"""
    if action != "preview-stop":
        raise HTTPException(status_code=403, detail="Preview 중지 요청을 확인할 수 없습니다.")
    with _preview_repository_scope(project_id, repositories, response) as repository:
        with database.engine.begin() as connection:
            job = read_job_for_repository(connection, task_id=str(task_id), project_id=project_id,
                                          repo_id=repository.repo_id, installation_id=repository.installation_id, run_id=str(run_id))
            owner = WorkspaceOwner.model_validate(job.approval.model_dump(include=set(WorkspaceOwner.model_fields)))
            return stop_run(connection, owner, str(run_id))


@contextmanager
def _preview_repository_scope(
    project_id: str, repositories: ReviewableRepositories, response: Response,
) -> Iterator[AllowedRepository]:
    """Preview API의 저장소 범위·상태 오류·캐시 정책 적용"""
    repository = repositories.get(project_id)
    if repository is None:
        raise HTTPException(status_code=404, detail="접근 가능한 프로젝트가 아닙니다.")
    try:
        yield repository
    except PreviewConflict:
        raise HTTPException(status_code=409, detail="Preview 슬롯이 사용 중이거나 재빌드의 스냅샷·이미지가 일치하지 않습니다.") from None
    except LookupError:
        raise HTTPException(status_code=404, detail="승인된 Preview 실행을 찾을 수 없습니다.") from None
    response.headers["Cache-Control"] = "no-store"


@workspace_router.get("/{task_id}/snapshots", summary="작업의 승인된 스냅샷 목록 조회", responses=READ_ERRORS)
def list_snapshots(
    project_id: ProfileId, task_id: UUID, repositories: ReviewableRepositories, response: Response,
) -> list[WorkspaceSnapshot]:
    """작업당 단일 봉인본의 체크섬과 커밋을 Explorer 탐색 참조로 반환"""
    with _read_scope(project_id, repositories, response) as (repository, policy):
        owner = _resolve_owner(repository, task_id, read_policy=policy)
        return [read_workspace_snapshot(owner)]


@workspace_router.get("/{task_id}/tree", summary="고정 스냅샷 디렉터리 조회", responses=READ_ERRORS)
def read_tree(
    project_id: ProfileId, task_id: UUID, content_sha256: ContentSha, repositories: ReviewableRepositories,
    response: Response, path: TreePathQuery = "",
) -> WorkspaceTree:
    """체크섬과 상대 경로로 지정한 디렉터리의 즉시 하위 항목 조회"""
    with _read_scope(project_id, repositories, response) as (repository, policy):
        return read_workspace_tree(_resolve_owner(repository, task_id, read_policy=policy), content_sha256, path)


@workspace_router.get("/{task_id}/file", summary="고정 스냅샷 UTF-8 파일 조회", responses=TEXT_ERRORS)
def read_file(
    project_id: ProfileId, task_id: UUID, content_sha256: ContentSha, path: FilePathQuery,
    repositories: ReviewableRepositories, response: Response,
) -> WorkspaceTextFile:
    """체크섬으로 고정한 스냅샷의 일반 텍스트를 JSON으로 반환"""
    with _read_scope(project_id, repositories, response) as (repository, policy):
        return read_workspace_file(_resolve_owner(repository, task_id, read_policy=policy), content_sha256, path)


@workspace_router.get("/{task_id}/diff", summary="승인된 스냅샷 두 개의 파일 차이 조회", responses=TEXT_ERRORS)
def read_diff(
    project_id: ProfileId, task_id: UUID, content_sha256: ContentSha, base_task_id: UUID, base_content_sha256: ContentSha,
    path: FilePathQuery, repositories: ReviewableRepositories, response: Response,
) -> WorkspaceFileDiff:
    """동일 프로젝트·설치·작업공간의 승인된 봉인본끼리만 비교"""
    with _read_scope(project_id, repositories, response) as (repository, policy):
        owner = _resolve_owner(repository, task_id, read_policy=policy)
        base = _resolve_owner(repository, base_task_id, read_policy=policy)
        return read_workspace_diff(owner, content_sha256, base, base_content_sha256, path)


@workspace_router.get(
    "/{task_id}/download", response_class=Response, summary="승인된 스냅샷 파일 다운로드",
    responses={**TEXT_ERRORS, 200: {"content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}}},
)
def download_file(
    project_id: ProfileId, task_id: UUID, content_sha256: ContentSha, path: FilePathQuery,
    repositories: ReviewableRepositories,
) -> Response:
    """보기에 사용한 동일 봉인본의 UTF-8 파일을 첨부 응답으로 제공"""
    with _read_scope(project_id, repositories) as (repository, policy):
        file = read_workspace_file(_resolve_owner(repository, task_id, read_policy=policy), content_sha256, path)
    filename = quote(file.path.rsplit("/", 1)[-1], safe="")
    return Response(file.content.encode("utf-8"), media_type="application/octet-stream", headers={
        "Content-Disposition": f"attachment; filename=workspace-file.txt; filename*=UTF-8''{filename}",
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    })


def _workspace_event_owner(
    project_id: ProfileId, task_id: UUID, repositories: ReviewableRepositories, response: Response,
) -> WorkspaceOwner:
    """스트림을 열기 전에 관리 세션의 프로젝트와 고정 작업 참조 확인"""
    with _read_scope(project_id, repositories, response) as (repository, policy):
        return _resolve_owner(repository, task_id, read_policy=policy)


def _event_snapshot(request: Request, owner: WorkspaceOwner, cursor: str | None, *, recheck: bool) -> WorkspaceSnapshot | None:
    """세션 확인 후 체크섬이 바뀐 경우에만 권한과 봉인 ZIP 검증"""
    session = require_github_session(request)
    try:
        candidate = read_workspace_manifest(owner)
    except FileNotFoundError:
        return None
    if candidate.content_sha256 == cursor:
        return None
    if recheck:
        with _read_scope(owner.project_id, get_reviewable_repositories(session)) as (repository, policy):
            if _resolve_owner(repository, UUID(owner.task_id), read_policy=policy) != owner:
                raise WorkspaceConflict("작업공간의 승인 범위가 변경되었습니다.")
    return read_workspace_snapshot(owner)


@workspace_router.get("/{task_id}/events", response_class=EventSourceResponse,
                      summary="작업 스냅샷 갱신 구독", responses=READ_ERRORS)
async def stream_workspace_events(
    request: Request, owner: Annotated[WorkspaceOwner, Depends(_workspace_event_owner)],
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID", pattern=r"^[a-f0-9]{64}$")] = None,
) -> AsyncIterator[ServerSentEvent]:
    """독립 체크섬 커서로 작업별 봉인 이벤트를 한 번만 전송"""
    cursor = last_event_id
    deadline = monotonic() + EVENT_WINDOW_SECONDS
    recheck = False
    while monotonic() < deadline:
        try:
            snapshot = await run_in_threadpool(_event_snapshot, request, owner, cursor, recheck=recheck)
        except (HTTPException, OSError, ValueError):
            return
        if snapshot is not None:
            cursor = snapshot.content_sha256
            yield ServerSentEvent(event="workspace_snapshot_changed", id=cursor, data={
                "project_id": snapshot.project_id, "task_id": snapshot.task_id,
                "base_sha": snapshot.base_sha, "content_sha256": cursor,
            })
        recheck = True
        await sleep(EVENT_POLL_SECONDS)
