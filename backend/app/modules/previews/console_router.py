"""승인된 동일 Preview 실행의 읽기 전용 진단과 SSE 재생"""

from asyncio import sleep
from collections.abc import AsyncIterator
from time import monotonic
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.sse import EventSourceResponse, ServerSentEvent

from app.core import database
from app.modules.auth.github_auth import require_github_session
from app.modules.previews.console_events import BATCH_SIZE, ConsoleEvent, read_events
from app.modules.previews.lifecycle import PreviewRun, read_console_run
from app.modules.projects.projects_router import ReviewableRepositories, get_reviewable_repositories
from app.modules.runtimes.contracts import ProfileId, RuntimeContract
from app.modules.workspaces.workspace_access import approved_repository, resolve_owner
from app.modules.workspaces.workspace_store import ContentSha, read_workspace_manifest


console_router = APIRouter(prefix="/api/projects/{project_id}/workspaces/{task_id}/preview/runs")
WINDOW_SECONDS = 30
POLL_SECONDS = 2
Check = Literal["pending", "passed", "failed", "not_run"]


class ConsoleBatch(RuntimeContract):
    """같은 실행의 상태·실제 빌드와 HTTP 확인 결과·진단 묶음"""

    run: PreviewRun
    build: Check
    http: Check
    events: list[ConsoleEvent]


def _read_batch(
    project_id: str, task_id: UUID, run_id: UUID, checksum: str, repositories: ReviewableRepositories, cursor: int,
) -> ConsoleBatch:
    """스냅샷 소유권을 다시 확인한 후 일관된 DB 읽기에서 콘솔 묶음 반환"""
    repository = approved_repository(project_id, repositories)
    try:
        owner = resolve_owner(repository, task_id, allow_history=True)
        if read_workspace_manifest(owner).content_sha256 != checksum:
            raise LookupError
        with database.engine.connect() as connection:
            run = read_console_run(connection, str(run_id), owner, checksum)
            events = read_events(connection, str(run_id), cursor)
    except (FileNotFoundError, LookupError, ValueError):
        raise HTTPException(status_code=404, detail="접근 가능한 Preview 콘솔을 찾을 수 없습니다.") from None
    except OSError:
        raise HTTPException(status_code=503, detail="Preview 콘솔 설정을 확인해 주세요.") from None
    build: Check = ("passed" if run.built_at is not None else "failed" if run.status == "build_failed"
                    else "pending" if run.status in ("queued", "building") else "not_run")
    http: Check = ("failed" if run.status == "health_failed" else "passed" if run.ready_at is not None
                   else "pending" if run.status == "checking" else "not_run")
    return ConsoleBatch(run=run, build=build, http=http, events=events)


def _authorize_console(
    project_id: ProfileId, task_id: UUID, run_id: UUID, content_sha256: ContentSha,
    repositories: ReviewableRepositories, response: Response,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID", pattern=r"^[0-9]{1,15}$")] = None,
) -> tuple[ConsoleBatch, int]:
    """인증·실행 불일치는 SSE 응답을 시작하기 전에 처리"""
    cursor = int(last_event_id or "0")
    response.headers["Cache-Control"] = "no-store"
    return _read_batch(project_id, task_id, run_id, content_sha256, repositories, cursor), cursor


@console_router.get("/{run_id}/console", response_class=EventSourceResponse, summary="Preview 콘솔 이벤트 재생")
async def stream_console(
    project_id: ProfileId, task_id: UUID, run_id: UUID, content_sha256: ContentSha,
    repositories: ReviewableRepositories, request: Request,
    authorized: Annotated[tuple[ConsoleBatch, int], Depends(_authorize_console)],
) -> AsyncIterator[ServerSentEvent]:
    """고정 창 동안 접근권을 갱신하고 마지막 커서 이후의 새 배치만 전송"""
    batch, cursor = authorized
    deadline = monotonic() + WINDOW_SECONDS
    fresh = repositories
    next_check = monotonic() + 10
    while True:
        if batch.events:
            cursor = batch.events[-1].seq
            yield ServerSentEvent(event="preview_console_batch", id=str(cursor), data=batch.model_dump(mode="json"))
        if monotonic() >= deadline:
            return
        await sleep(0 if len(batch.events) == BATCH_SIZE else POLL_SECONDS)
        try:
            batch = await run_in_threadpool(_read_batch, project_id, task_id, run_id, content_sha256, fresh, cursor)
            if batch.events or monotonic() >= next_check:
                session = await run_in_threadpool(require_github_session, request)
                fresh = await run_in_threadpool(get_reviewable_repositories, session)
                batch = await run_in_threadpool(_read_batch, project_id, task_id, run_id, content_sha256, fresh, cursor)
                next_check = monotonic() + 10
        except (HTTPException, OSError):
            return
