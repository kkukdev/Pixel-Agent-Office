"""정기 리서치 예약 등록·목록·활성 전환·삭제·회차 이력 조회 API 라우터 모듈"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response

from app.modules.auth.github_auth import require_github_session
from app.modules.scheduling.research_schedule_repository import (
    ResearchSchedule,
    ResearchScheduleActivity,
    ResearchScheduleRequest,
    ResearchScheduleRun,
    archive_research_schedule,
    create_research_schedule,
    list_research_schedule_runs,
    list_research_schedules,
    set_research_schedule_enabled,
)


research_schedules_router = APIRouter(
    prefix="/api/research-schedules",
    dependencies=[Depends(require_github_session)],
    responses={401: {"description": "GitHub 세션이 없거나 유효하지 않음"}},
)


@research_schedules_router.post(
    "",
    status_code=201,
    summary="정기 리서치 예약 등록",
    responses={403: {"description": "예약 등록 요청을 확인할 수 없음"}},
)
def register_research_schedule(
    request: ResearchScheduleRequest,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> ResearchSchedule:
    """시작 시각 또는 전달 목표 시각 기준 매일 반복 정기 리서치 예약 등록"""
    if action != "research-schedule-create":
        raise HTTPException(status_code=403, detail="리서치 예약 등록 요청을 확인할 수 없습니다.")
    return create_research_schedule(request)


@research_schedules_router.get("", summary="정기 리서치 예약 목록 조회")
def read_research_schedules(
    limit: Annotated[int, Query(ge=1, le=100, description="최대 반환 예약 수")] = 20,
    offset: Annotated[int, Query(ge=0, le=2**63 - 1, description="목록 앞에서 건너뛸 예약 수")] = 0,
) -> list[ResearchSchedule]:
    """저장된 정기 리서치 예약 목록을 최신 등록순으로 조회"""
    return list_research_schedules(limit, offset)


@research_schedules_router.patch(
    "/{schedule_id}",
    summary="정기 리서치 예약 일시 중지 또는 재개",
    responses={
        403: {"description": "예약 변경 요청을 확인할 수 없음"},
        404: {"description": "해당 예약을 찾을 수 없음"},
    },
)
def update_research_schedule_activity(
    schedule_id: UUID,
    request: ResearchScheduleActivity,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> ResearchSchedule:
    """신규 회차 생성 활성 여부 변경(이미 생성된 작업 상태 유지)"""
    if action != "research-schedule-update":
        raise HTTPException(status_code=403, detail="리서치 예약 변경 요청을 확인할 수 없습니다.")
    schedule = set_research_schedule_enabled(str(schedule_id), request.enabled)
    if schedule is None:
        raise HTTPException(status_code=404, detail="리서치 예약을 찾을 수 없습니다.")
    return schedule


@research_schedules_router.delete(
    "/{schedule_id}",
    status_code=204,
    summary="정기 리서치 예약 삭제",
    responses={
        403: {"description": "예약 삭제 요청을 확인할 수 없음"},
        404: {"description": "해당 예약을 찾을 수 없음"},
    },
)
def delete_research_schedule(
    schedule_id: UUID,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> Response:
    """예약 보관 처리로 신규 회차 생성 중단 및 기존 실행 이력 보존"""
    if action != "research-schedule-delete":
        raise HTTPException(status_code=403, detail="리서치 예약 삭제 요청을 확인할 수 없습니다.")
    if not archive_research_schedule(str(schedule_id)):
        raise HTTPException(status_code=404, detail="리서치 예약을 찾을 수 없습니다.")
    return Response(status_code=204)


@research_schedules_router.get(
    "/{schedule_id}/runs",
    summary="정기 리서치 예약 회차 조회",
    responses={404: {"description": "해당 예약을 찾을 수 없음"}},
)
def read_research_schedule_runs(
    schedule_id: UUID,
    limit: Annotated[int, Query(ge=1, le=100, description="최대 반환 회차 수")] = 20,
    offset: Annotated[int, Query(ge=0, le=2**63 - 1, description="목록 앞에서 건너뛸 회차 수")] = 0,
) -> list[ResearchScheduleRun]:
    """최신 회차의 작업 상태·전달 상태·예정 시각·실행 시도 이력 조회"""
    runs = list_research_schedule_runs(str(schedule_id), limit, offset)
    if runs is None:
        raise HTTPException(status_code=404, detail="리서치 예약을 찾을 수 없습니다.")
    return runs
