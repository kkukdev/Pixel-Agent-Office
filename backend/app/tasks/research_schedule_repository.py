from datetime import UTC, datetime
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import text

from app.database import engine
from app.tasks.tool_permissions import DEFAULT_PERMISSION_MODE, PermissionMode


DEFAULT_LEAD_MINUTES = 30


class ResearchScheduleDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    instruction: str = Field(min_length=1, description="Researcher에게 전달할 조사 지시")
    time_mode: Literal["start_at", "deliver_by"] = Field(description="시작 시각 또는 전달 목표 시각")
    local_time: str = Field(pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$", description="매일 반복할 시각 HH:MM")
    utc_offset_minutes: int = Field(default=540, ge=-840, le=840, strict=True, description="UTC와의 시차를 분 단위로 지정")
    lead_minutes: int | None = Field(
        default=None, ge=1, le=1439, strict=True, description="전달 목표 시각보다 먼저 시작할 분. 전달 목표의 기본값은 30분",
    )
    permission_mode: PermissionMode = DEFAULT_PERMISSION_MODE


class ResearchScheduleRequest(ResearchScheduleDefinition):
    confirm_autonomous: bool = Field(default=False, strict=True, description="반복 실행에 권한 모드 C 사용을 확인")

    @model_validator(mode="after")
    def validate_schedule(self) -> "ResearchScheduleRequest":
        """시간 의미에 맞는 사전 시작 시간과 자율 실행 확인을 검증한다."""
        if self.time_mode == "start_at" and self.lead_minutes is not None:
            raise ValueError("사전 시작 시간은 전달 목표 시각 예약에서만 지정할 수 있습니다.")
        if self.permission_mode == "C" and not self.confirm_autonomous:
            raise ValueError("반복 실행에 권한 모드 C 사용을 확인해 주세요.")
        if self.time_mode == "deliver_by" and self.lead_minutes is None:
            self.lead_minutes = DEFAULT_LEAD_MINUTES
        return self


class ResearchSchedule(ResearchScheduleDefinition):
    schedule_id: UUID
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def use_utc_created_at(cls, value: datetime) -> datetime:
        """SQLite의 CURRENT_TIMESTAMP로 저장된 시각을 UTC로 반환한다."""
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def create_research_schedule(request: ResearchScheduleRequest) -> ResearchSchedule:
    """검증한 예약을 저장한 뒤 클라이언트가 조회할 예약 ID를 반환한다."""
    with engine.begin() as connection:
        row = connection.execute(
            text("""
                INSERT INTO research_schedules (
                    schedule_id, instruction, time_mode, local_time, utc_offset_minutes,
                    lead_minutes, permission_mode
                )
                VALUES (
                    :schedule_id, :instruction, :time_mode, :local_time, :utc_offset_minutes,
                    :lead_minutes, :permission_mode
                )
                RETURNING schedule_id, instruction, time_mode, local_time, utc_offset_minutes,
                          lead_minutes, permission_mode, created_at
            """),
            {"schedule_id": str(uuid4()), **request.model_dump(exclude={"confirm_autonomous"})},
        ).mappings().one()
        return ResearchSchedule.model_validate(row)


def list_research_schedules(limit: int, offset: int) -> list[ResearchSchedule]:
    """등록 시간이 최근인 예약부터 지정된 범위를 반환한다."""
    with engine.connect() as connection:
        rows = connection.execute(
            text("""
                SELECT schedule_id, instruction, time_mode, local_time, utc_offset_minutes,
                       lead_minutes, permission_mode, created_at
                FROM research_schedules
                ORDER BY created_at DESC, rowid DESC
                LIMIT :limit OFFSET :offset
            """),
            {"limit": limit, "offset": offset},
        ).mappings()
        return [ResearchSchedule.model_validate(row) for row in rows]
