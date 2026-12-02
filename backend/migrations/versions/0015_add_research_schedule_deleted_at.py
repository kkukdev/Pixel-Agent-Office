"""Retain archived research schedules for their run history."""

import sqlalchemy as sa
from alembic import op


revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """삭제된 예약을 목록과 스케줄러에서 제외할 시각을 기록한다."""
    op.add_column("research_schedules", sa.Column("deleted_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    """삭제된 예약이 없을 때 삭제 시각 열을 제거한다."""
    if op.get_bind().execute(sa.text("SELECT 1 FROM research_schedules WHERE deleted_at IS NOT NULL LIMIT 1")).scalar():
        raise RuntimeError("삭제된 리서치 예약이 있어 이전 스키마로 되돌릴 수 없습니다.")
    op.drop_column("research_schedules", "deleted_at")
