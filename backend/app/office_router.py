from asyncio import sleep
from collections.abc import AsyncIterator, Callable, Mapping
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, Field

from app.agent_settings import AgentSettings, AgentSettingsError, load_agent_settings
from app.auth.github_auth import require_github_session
from app.tasks.task_leases import LeasedOfficeSeat, read_leased_office_seats
from app.tasks.task_repository import (
    count_active_reviews,
    list_task_status_events,
    read_task_snapshot,
)


office_router = APIRouter()


class DeveloperReviewStatus(BaseModel):
    queued: int
    running: int


class OfficeAgentSettings(AgentSettings):
    leased_seats: list[LeasedOfficeSeat] = Field(
        description="유효한 실행 임대가 점유한 좌석과 점유 당시의 역할·외형",
    )


@office_router.get("/api/health", summary="API 서버 상태 확인")
def health_check() -> dict[str, str]:
    """
    API 서버가 HTTP 요청에 응답하는지 확인
    """
    return {"status": "ok"}


@office_router.get(
    "/api/office/developer-status",
    dependencies=[Depends(require_github_session)],
    summary="Developer 리뷰 상태 조회",
)
def read_developer_status() -> DeveloperReviewStatus:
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
    """설정의 좌석 배치와 실행 중인 작업의 좌석을 함께 반환한다."""
    try:
        settings = load_agent_settings()
    except AgentSettingsError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    return OfficeAgentSettings(roles=settings.roles, leased_seats=read_leased_office_seats())


def create_events_router(
    serialize_task_summary: Callable[[Mapping[str, Any]], dict[str, Any]],
) -> APIRouter:
    """작업 스냅샷 직렬화 함수를 주입받아 SSE 이벤트 스트림 라우터를 생성한다."""
    events_router = APIRouter()

    @events_router.get(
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
                            serialize_task_summary(task)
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

    return events_router
