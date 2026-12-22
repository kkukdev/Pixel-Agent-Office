"""정기 리서치 예약 정의·조회·활성 전환·보관 및 회차/시도 이력 저장소 모듈"""

from collections.abc import Mapping
from datetime import UTC, date, datetime
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import bindparam, text
from sqlalchemy.engine import Connection

from app.core.database import engine
from app.modules.research.search_settings import WebSearchMode
from app.modules.permissions.tool_permissions import DEFAULT_PERMISSION_MODE, PermissionMode


DEFAULT_LEAD_MINUTES = 30


class ResearchScheduleDefinition(BaseModel):
    """정기 리서치 예약 공통 설정 필드 스키마"""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    instruction: str = Field(min_length=1, description="Researcher에게 전달할 조사 지시")
    time_mode: Literal["start_at", "deliver_by"] = Field(description="시작 시각 또는 전달 목표 시각")
    local_time: str = Field(pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$", description="매일 반복할 시각 HH:MM")
    utc_offset_minutes: int = Field(default=540, ge=-840, le=840, strict=True, description="UTC와의 시차를 분 단위로 지정")
    lead_minutes: int | None = Field(
        default=None, ge=1, le=1439, strict=True, description="전달 목표 시각보다 먼저 시작할 분. 전달 목표의 기본값은 30분",
    )
    permission_mode: PermissionMode = DEFAULT_PERMISSION_MODE
    web_search_mode: WebSearchMode | None = Field(
        default=None,
        description="정기 리서치 웹 검색 모드(auto/on/off, 생략 시 역할 기본값 적용)",
    )
    enabled: bool = Field(default=True, strict=True, description="새 회차를 생성할지 여부")
    recovery_window_minutes: int = Field(
        default=60, ge=0, le=1440, strict=True,
        description="놓친 시작 시각으로부터 복구할 수 있는 시간. 0이면 예정 시각이 속한 분에만 등록",
    )
    max_retries: int = Field(default=2, ge=0, le=5, strict=True, description="일시적인 실패 후 다시 시도할 최대 횟수")


class ResearchScheduleRequest(ResearchScheduleDefinition):
    """정기 리서치 예약 신규 등록 요청 스키마"""

    confirm_autonomous: bool = Field(default=False, strict=True, description="반복 실행에 권한 모드 C 사용을 확인")

    @model_validator(mode="after")
    def validate_schedule(self) -> "ResearchScheduleRequest":
        """시간 모드별 사전 시작 분 검증, 권한 모드 C 확인 및 기본 리드 타임 보정"""
        if self.time_mode == "start_at" and self.lead_minutes is not None:
            raise ValueError("사전 시작 시간은 전달 목표 시각 예약에서만 지정할 수 있습니다.")
        if self.permission_mode == "C" and not self.confirm_autonomous:
            raise ValueError("반복 실행에 권한 모드 C 사용을 확인해 주세요.")
        if self.time_mode == "deliver_by" and self.lead_minutes is None:
            self.lead_minutes = DEFAULT_LEAD_MINUTES
        return self


class ResearchSchedule(ResearchScheduleDefinition):
    """저장된 정기 리서치 예약 응답 스키마"""

    schedule_id: UUID
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def use_utc_created_at(cls, value: datetime) -> datetime:
        """SQLite `CURRENT_TIMESTAMP` 기반 naive 시각을 UTC aware datetime으로 정규화"""
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class ResearchScheduleActivity(BaseModel):
    """정기 리서치 예약 활성·일시 중지 변경 요청 스키마"""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = Field(strict=True)


class ResearchRunAttempt(BaseModel):
    """정기 리서치 단일 회차 내 개별 실행 시도 이력 응답 스키마"""

    model_config = ConfigDict(val_temporal_unit="seconds")

    attempt_number: int
    finished_at: datetime
    error_code: str | None
    retry_at: datetime | None


class ResearchScheduleRun(BaseModel):
    """정기 리서치 회차별 작업 상태·전달 판정·재시도 이력 응답 스키마"""

    model_config = ConfigDict(val_temporal_unit="seconds")

    local_date: date
    task_id: UUID
    status: str
    scheduled_start_at: datetime
    delivery_due_at: datetime | None
    enqueued_at: datetime
    completed_at: datetime | None
    delivery_status: Literal["pending", "on_time", "late", "overdue", "undelivered"] | None
    max_retries: int
    next_retry_at: datetime | None
    attempts: list[ResearchRunAttempt] = Field(default_factory=list)


_SCHEDULE_COLUMNS = """
    schedule_id, instruction, time_mode, local_time, utc_offset_minutes, lead_minutes,
    permission_mode, web_search_mode, enabled, recovery_window_minutes, max_retries, created_at
"""


def _read_schedule(row: Mapping[str, object]) -> ResearchSchedule:
    """SQLite 정수 `enabled` 컬럼을 불리언으로 변환해 `ResearchSchedule` 모델 생성"""
    return ResearchSchedule.model_validate({**row, "enabled": bool(row["enabled"])})


def create_research_schedule(request: ResearchScheduleRequest) -> ResearchSchedule:
    """검증된 정기 리서치 예약 저장 및 생성된 예약 레코드 반환"""
    with engine.begin() as connection:
        row = connection.execute(
            text(f"""
                INSERT INTO research_schedules (
                    schedule_id, instruction, time_mode, local_time, utc_offset_minutes,
                    lead_minutes, permission_mode, web_search_mode, enabled, recovery_window_minutes, max_retries
                )
                VALUES (
                    :schedule_id, :instruction, :time_mode, :local_time, :utc_offset_minutes,
                    :lead_minutes, :permission_mode, :web_search_mode, :enabled, :recovery_window_minutes, :max_retries
                )
                RETURNING {_SCHEDULE_COLUMNS}
            """),
            {"schedule_id": str(uuid4()), **request.model_dump(exclude={"confirm_autonomous"})},
        ).mappings().one()
        return _read_schedule(row)


def list_research_schedules(limit: int, offset: int) -> list[ResearchSchedule]:
    """삭제되지 않은 정기 리서치 예약을 최신 등록순으로 범위 조회"""
    with engine.connect() as connection:
        rows = connection.execute(
            text(f"""
                SELECT {_SCHEDULE_COLUMNS}
                FROM research_schedules
                WHERE deleted_at IS NULL
                ORDER BY created_at DESC, rowid DESC
                LIMIT :limit OFFSET :offset
            """),
            {"limit": limit, "offset": offset},
        ).mappings()
        return [_read_schedule(row) for row in rows]


def set_research_schedule_enabled(schedule_id: str, enabled: bool) -> ResearchSchedule | None:
    """정기 리서치 예약의 신규 회차 생성 활성 여부 변경 및 갱신된 예약 반환"""
    with engine.begin() as connection:
        row = connection.execute(
            text(f"""
                UPDATE research_schedules
                SET enabled = :enabled
                WHERE schedule_id = :schedule_id AND deleted_at IS NULL
                RETURNING {_SCHEDULE_COLUMNS}
            """),
            {"schedule_id": schedule_id, "enabled": enabled},
        ).mappings().one_or_none()
        return _read_schedule(row) if row is not None else None


def archive_research_schedule(schedule_id: str) -> bool:
    """예약을 소프트 삭제(`deleted_at`) 처리해 목록 제외 및 신규 회차 생성 중단"""
    with engine.begin() as connection:
        return connection.execute(
            text("""
                UPDATE research_schedules
                SET enabled = 0, deleted_at = COALESCE(deleted_at, CURRENT_TIMESTAMP)
                WHERE schedule_id = :schedule_id
                RETURNING schedule_id
            """),
            {"schedule_id": schedule_id},
        ).scalar_one_or_none() is not None


def list_enabled_research_schedules() -> list[tuple[ResearchSchedule, str | None]]:
    """활성 정기 리서치 예약과 각 예약의 마지막 생성 회차 현지 날짜 조회"""
    with engine.connect() as connection:
        rows = connection.execute(text(f"""
            SELECT {_SCHEDULE_COLUMNS},
                   (SELECT MAX(run.local_date) FROM research_schedule_runs AS run
                    WHERE run.schedule_id = research_schedules.schedule_id) AS last_local_date
            FROM research_schedules
            WHERE enabled = 1 AND deleted_at IS NULL
            ORDER BY created_at, rowid
        """)).mappings()
        return [
            (_read_schedule({key: row[key] for key in row if key != "last_local_date"}), row["last_local_date"])
            for row in rows
        ]


def _fetch_schedule_runs(
    connection: Connection,
    schedule_id: str,
    limit: int,
    offset: int,
) -> dict[str, ResearchScheduleRun]:
    """예약 소속 최근 회차의 완료 시각과 전달 목표 대비 상태(`delivery_status`) 산출 조회"""
    # recent_runs -> runs_with_completion CTE로 완료 시각을 1회 산출한 뒤 목표 시각 대비 전달 상태 분류
    rows = connection.execute(
        text("""
            WITH recent_runs AS (
                SELECT run.local_date, run.task_id, task.status, run.scheduled_start_at,
                       run.delivery_due_at, run.enqueued_at, run.max_retries, run.next_retry_at
                FROM research_schedule_runs AS run
                JOIN tasks AS task ON task.task_id = run.task_id
                WHERE run.schedule_id = :schedule_id
                ORDER BY run.local_date DESC
                LIMIT :limit OFFSET :offset
            ),
            runs_with_completion AS (
                SELECT recent_runs.*,
                       CASE WHEN status = 'completed' THEN (
                           SELECT unixepoch(history.changed_at) FROM task_status_history AS history
                           WHERE history.task_id = recent_runs.task_id AND history.status = 'completed'
                           ORDER BY history.id DESC LIMIT 1
                       ) END AS completed_at
                FROM recent_runs
            )
            SELECT runs_with_completion.*,
                   CASE
                       WHEN delivery_due_at IS NULL THEN NULL
                       WHEN completed_at <= delivery_due_at THEN 'on_time'
                       WHEN completed_at > delivery_due_at THEN 'late'
                       WHEN status = 'completed' THEN NULL
                       WHEN status IN ('failed', 'blocked', 'cancelled') THEN 'undelivered'
                       WHEN delivery_due_at < unixepoch() THEN 'overdue'
                       ELSE 'pending'
                   END AS delivery_status
            FROM runs_with_completion
            ORDER BY local_date DESC
        """),
        {"schedule_id": schedule_id, "limit": limit, "offset": offset},
    ).mappings()
    return {row["task_id"]: ResearchScheduleRun.model_validate(row) for row in rows}


def _attach_run_attempts(
    connection: Connection,
    runs: dict[str, ResearchScheduleRun],
) -> None:
    """조회된 회차 사전에 각 작업의 재시도 이력을 시도 번호순으로 병합"""
    attempts = connection.execute(
        text("""
            SELECT task_id, attempt_number, finished_at, error_code, retry_at
            FROM research_run_attempts
            WHERE task_id IN :task_ids
            ORDER BY task_id, attempt_number
        """).bindparams(bindparam("task_ids", expanding=True)),
        {"task_ids": tuple(runs)},
    ).mappings()
    for attempt in attempts:
        runs[attempt["task_id"]].attempts.append(ResearchRunAttempt.model_validate(attempt))


def list_research_schedule_runs(
    schedule_id: str, limit: int, offset: int,
) -> list[ResearchScheduleRun] | None:
    """예약 존재 여부 확인 후 최신 회차별 상태·시도 이력 목록 반환(보관된 예약 이력 포함)"""
    with engine.connect() as connection:
        exists = connection.execute(
            text("SELECT 1 FROM research_schedules WHERE schedule_id = :schedule_id"),
            {"schedule_id": schedule_id},
        ).scalar()
        if exists is None:
            return None

        runs = _fetch_schedule_runs(connection, schedule_id, limit, offset)
        if not runs:
            return []

        _attach_run_attempts(connection, runs)
        return list(runs.values())
