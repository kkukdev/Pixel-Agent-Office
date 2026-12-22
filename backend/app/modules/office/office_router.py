"""헬스체크, 오피스 에이전트·좌석 상태 조회 및 작업 SSE 스트림 라우터 모듈"""

from asyncio import CancelledError, sleep
from collections.abc import AsyncIterator
from time import monotonic
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, Field

from app.modules.agents.agent_settings import AgentSettings, AgentSettingsError, load_agent_settings
from app.modules.auth.github_auth import require_github_session
from app.core.operational_log import log_event
from app.workers.task_leases import LeasedOfficeSeat, read_leased_office_seats
from app.modules.tasks.task_query_repository import (
    count_active_reviews,
    list_task_status_events,
    read_task_snapshot,
)
from app.modules.tasks.task_schemas import _task_summary_from_row


office_router = APIRouter()


class DeveloperReviewStatus(BaseModel):
    """Developer 역할의 대기·실행 PR 리뷰 수 응답 모델"""

    queued: int
    running: int


class OfficeAgentSettings(AgentSettings):
    """역할별 좌석 배치와 현재 임대 점유 좌석 통합 응답 모델"""

    leased_seats: list[LeasedOfficeSeat] = Field(
        description="유효한 실행 임대가 점유한 좌석과 점유 당시의 역할·외형",
    )


@office_router.get("/api/health", summary="API 서버 상태 확인")
def health_check() -> dict[str, str]:
    """API 서버 HTTP 응답 가능 여부 확인

    Returns:
        정상 상태 표시 딕셔너리(`{"status": "ok"}`)
    """
    return {"status": "ok"}


@office_router.get(
    "/api/office/developer-status",
    dependencies=[Depends(require_github_session)],
    summary="Developer 리뷰 상태 조회",
)
def read_developer_status() -> DeveloperReviewStatus:
    """대기 중 및 실행 중인 PR 리뷰 건수 조회

    Returns:
        대기·실행 리뷰 건수를 담은 `DeveloperReviewStatus`
    """
    queued, running = count_active_reviews()
    return DeveloperReviewStatus(queued=queued, running=running)


@office_router.get(
    "/api/office/agents",
    dependencies=[Depends(require_github_session)],
    summary="에이전트 역할과 좌석 설정 조회",
    responses={
        401: {"description": "GitHub 세션이 없거나 유효하지 않음"},
        503: {"description": "에이전트 설정을 읽거나 검증할 수 없음"},
    },
)
def read_office_agents() -> OfficeAgentSettings:
    """설정의 역할·좌석 배치와 현재 유효 임대가 점유한 좌석 목록 조회

    Returns:
        역할 목록과 임대 좌석 목록을 포함한 `OfficeAgentSettings`

    Raises:
        HTTPException: 에이전트 설정 로드 또는 검증 실패 시 `503`
    """
    try:
        settings = load_agent_settings()
    except AgentSettingsError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    return OfficeAgentSettings(roles=settings.roles, leased_seats=read_leased_office_seats())


@office_router.get(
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
    """초기 스냅샷 또는 재연결 커서 이후 작업 상태 변경 이벤트 스트림 전송

    Args:
        request: 스트림 유지 중 세션 만료 재검증에 사용할 요청 객체
        last_event_id: 클라이언트 재연결 시 마지막 수신 이벤트 ID

    Yields:
        `task_snapshot` 또는 `task_status_changed` SSE 이벤트
    """
    started_at = monotonic()
    close_status = "client_closed"
    try:
        oldest_id, newest_id, tasks = await run_in_threadpool(read_task_snapshot)
        require_github_session(request)

        # 최초 연결이거나 보관 범위를 벗어난 커서이면 전체 스냅샷 재전송
        if last_event_id is None or not oldest_id - 1 <= last_event_id <= newest_id:
            cursor = newest_id
            log_event("sse_connected", service="sse", operation="stream_task_events", status="snapshot")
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
            log_event("sse_connected", service="sse", operation="stream_task_events", status="resumed")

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
        # 스트림 연결 중 로그아웃 또는 세션 만료 시 전송 종료
        close_status = "session_expired"
        return
    except CancelledError:
        close_status = "client_disconnected"
        raise
    finally:
        log_event(
            "sse_disconnected",
            service="sse",
            operation="stream_task_events",
            status=close_status,
            elapsed_ms=round((monotonic() - started_at) * 1000),
        )
