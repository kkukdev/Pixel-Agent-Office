"""Store retry policy and attempt history for research runs."""

import sqlalchemy as sa
from alembic import op


revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """예약별 재시도 한도, 회차별 다음 실행 시각과 시도 이력을 추가한다."""
    op.add_column(
        "research_schedules",
        sa.Column("max_retries", sa.Integer(), nullable=False, server_default=sa.text("2")),
    )
    op.add_column(
        "research_schedule_runs",
        sa.Column("max_retries", sa.Integer(), nullable=False, server_default=sa.text("2")),
    )
    op.add_column(
        "research_schedule_runs",
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
    )
    op.add_column("research_schedule_runs", sa.Column("next_retry_at", sa.BigInteger(), nullable=True))
    op.create_table(
        "research_run_attempts",
        sa.Column("task_id", sa.String(36), sa.ForeignKey("research_schedule_runs.task_id"), primary_key=True),
        sa.Column("attempt_number", sa.Integer(), primary_key=True),
        sa.Column("finished_at", sa.BigInteger(), nullable=False),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("retry_at", sa.BigInteger(), nullable=True),
    )


def downgrade() -> None:
    """시도 이력이 비어 있을 때만 이전 회차 구조로 되돌린다."""
    if op.get_bind().execute(sa.text("SELECT 1 FROM research_run_attempts LIMIT 1")).scalar():
        raise RuntimeError("리서치 실행 시도 이력이 있어 이전 스키마로 되돌릴 수 없습니다.")
    op.drop_table("research_run_attempts")
    op.drop_column("research_schedule_runs", "next_retry_at")
    op.drop_column("research_schedule_runs", "attempt_count")
    op.drop_column("research_schedule_runs", "max_retries")
    op.drop_column("research_schedules", "max_retries")
