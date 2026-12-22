"""정기 리서치 회차 도래 시각 계산 및 Researcher 작업 멱등 등록 스케줄러 모듈"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, timezone

from sqlalchemy import text

from app.core.database import engine
from app.core.operational_log import log_event
from app.modules.scheduling.research_schedule_repository import ResearchSchedule, list_enabled_research_schedules
from app.modules.tasks.task_repository import insert_command_task


@dataclass(frozen=True)
class ResearchOccurrence:
    """특정 현지 날짜에 해당하는 정기 리서치 회차의 시작·전달 목표 시각"""

    local_date: date
    start: datetime
    delivery_due: datetime | None


def _due_occurrence(schedule: ResearchSchedule, now: datetime) -> ResearchOccurrence | None:
    """현재 시각 이전 가장 최근 회차의 복구 가능 여부 판별 및 해당 회차 정보 반환"""
    offset = timezone(timedelta(minutes=schedule.utc_offset_minutes))
    lead = timedelta(minutes=schedule.lead_minutes or 0)
    local_now = now.astimezone(offset)
    # 자정 직전 사전 시작도 전달 목표일의 회차 날짜로 귀속
    local_target = datetime.combine((local_now + lead).date(), time.fromisoformat(schedule.local_time), offset)
    if local_target - lead > local_now:
        local_target -= timedelta(days=1)

    start = (local_target - lead).astimezone(UTC)
    recovery_window = timedelta(minutes=max(1, schedule.recovery_window_minutes))
    # 예약 생성 시각 이전 회차이거나 복구 허용 창을 초과한 회차는 생성 제외
    if start < schedule.created_at or now - start >= recovery_window:
        return None

    return ResearchOccurrence(
        local_date=local_target.date(),
        start=start,
        delivery_due=local_target.astimezone(UTC) if schedule.time_mode == "deliver_by" else None,
    )


def enqueue_due_research_runs(now: datetime | None = None) -> int:
    """실행 기한이 도래한 정기 리서치 회차와 Researcher 작업을 단일 트랜잭션으로 멱등 등록"""
    if now is None:
        now = datetime.now(UTC)
    if now.utcoffset() is None:
        raise ValueError("예약 검사 시각에는 시간대가 필요합니다.")

    due: list[tuple[ResearchSchedule, ResearchOccurrence]] = []
    for schedule, last_local_date in list_enabled_research_schedules():
        occurrence = _due_occurrence(schedule, now)
        if occurrence and (last_local_date is None or occurrence.local_date.isoformat() > last_local_date):
            due.append((schedule, occurrence))
    if not due:
        return 0

    created = 0
    with engine.begin() as connection:
        for schedule, occurrence in due:
            key = {"schedule_id": str(schedule.schedule_id), "local_date": occurrence.local_date.isoformat()}
            # 쓰기 시점에 예약 활성 상태와 동일·이후 날짜 중복 등록을 재검증해 다중 워커 경합 차단
            chosen = connection.execute(
                text("""
                    INSERT INTO research_schedule_runs
                        (schedule_id, local_date, scheduled_start_at, delivery_due_at, enqueued_at, max_retries)
                    SELECT schedule_id, :local_date, :scheduled_start_at, :delivery_due_at, :enqueued_at, max_retries
                    FROM research_schedules
                    WHERE schedule_id = :schedule_id AND enabled = 1 AND deleted_at IS NULL
                        AND NOT EXISTS (
                            SELECT 1 FROM research_schedule_runs
                            WHERE schedule_id = :schedule_id AND local_date >= :local_date
                        )
                    ON CONFLICT (schedule_id, local_date) DO NOTHING
                    RETURNING schedule_id
                """),
                {
                    **key,
                    "scheduled_start_at": int(occurrence.start.timestamp()),
                    "delivery_due_at": int(occurrence.delivery_due.timestamp()) if occurrence.delivery_due else None,
                    "enqueued_at": int(now.timestamp()),
                },
            ).scalar_one_or_none()
            if chosen is None:
                continue

            task_id = insert_command_task(
                connection,
                role_id="researcher",
                routing_mode="direct",
                instruction=schedule.instruction,
                target_repo_id=None,
                permission_mode=schedule.permission_mode,
                web_search_mode=schedule.web_search_mode,
            )
            connection.execute(
                text("""
                    UPDATE research_schedule_runs SET task_id = :task_id
                    WHERE schedule_id = :schedule_id AND local_date = :local_date
                """),
                {**key, "task_id": task_id},
            )
            log_event(
                "research_run_enqueued",
                schedule_id=str(schedule.schedule_id),
                task_id=task_id,
                role_id="researcher",
                status="queued",
            )
            created += 1

    return created
