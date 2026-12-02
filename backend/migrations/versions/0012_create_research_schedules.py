"""Store daily research schedules."""

import sqlalchemy as sa
from alembic import op


revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """매일 반복할 리서치 시각과 권한 모드를 저장할 테이블을 만든다."""
    op.create_table(
        "research_schedules",
        sa.Column("schedule_id", sa.String(36), primary_key=True),
        sa.Column("instruction", sa.Text(), nullable=False),
        sa.Column("time_mode", sa.String(10), nullable=False),
        sa.Column("local_time", sa.String(5), nullable=False),
        sa.Column("utc_offset_minutes", sa.Integer(), nullable=False),
        sa.Column("lead_minutes", sa.Integer(), nullable=True),
        sa.Column("permission_mode", sa.String(1), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.CheckConstraint("length(trim(instruction)) > 0", name="ck_research_schedules_instruction"),
        sa.CheckConstraint(
            "local_time GLOB '[0-2][0-9]:[0-5][0-9]' AND local_time < '24:00'",
            name="ck_research_schedules_local_time",
        ),
        sa.CheckConstraint(
            "utc_offset_minutes BETWEEN -840 AND 840",
            name="ck_research_schedules_utc_offset",
        ),
        sa.CheckConstraint(
            "(time_mode = 'start_at' AND lead_minutes IS NULL) OR "
            "(time_mode = 'deliver_by' AND lead_minutes IS NOT NULL AND lead_minutes BETWEEN 1 AND 1439)",
            name="ck_research_schedules_time_mode",
        ),
        sa.CheckConstraint(
            "permission_mode IN ('A', 'B', 'C')",
            name="ck_research_schedules_permission_mode",
        ),
    )


def downgrade() -> None:
    """예약이 비어 있는 경우 예약 테이블을 제거한다."""
    if op.get_bind().execute(sa.text("SELECT 1 FROM research_schedules LIMIT 1")).scalar():
        raise RuntimeError("저장된 리서치 예약이 있어 이전 스키마로 되돌릴 수 없습니다.")
    op.drop_table("research_schedules")
