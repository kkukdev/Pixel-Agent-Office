"""Track daily research schedule occurrences."""

import sqlalchemy as sa
from alembic import op


revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """예약별 복구 유예 시간과 중복 생성 방지용 회차를 저장한다."""
    op.add_column("research_schedules", sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column(
        "research_schedules",
        sa.Column("recovery_window_minutes", sa.Integer(), nullable=False, server_default=sa.text("60")),
    )
    op.create_table(
        "research_schedule_runs",
        sa.Column("schedule_id", sa.String(36), sa.ForeignKey("research_schedules.schedule_id"), primary_key=True),
        sa.Column("local_date", sa.Date(), primary_key=True),
        sa.Column("task_id", sa.String(36), sa.ForeignKey("tasks.task_id"), unique=True, nullable=True),
        sa.Column("scheduled_start_at", sa.BigInteger(), nullable=False),
        sa.Column("delivery_due_at", sa.BigInteger(), nullable=True),
        sa.Column("enqueued_at", sa.BigInteger(), nullable=False),
    )


def downgrade() -> None:
    """생성된 회차가 없는 경우 회차 테이블과 실행 정책을 제거한다."""
    if op.get_bind().execute(sa.text("SELECT 1 FROM research_schedule_runs LIMIT 1")).scalar():
        raise RuntimeError("등록된 리서치 회차가 있어 이전 스키마로 되돌릴 수 없습니다.")
    op.drop_table("research_schedule_runs")
    op.drop_column("research_schedules", "recovery_window_minutes")
    op.drop_column("research_schedules", "enabled")
