"""Create requirement change requests."""

import sqlalchemy as sa
from alembic import op


revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """변경안, 승인·거절 결정, 거절 후 선택을 기록할 테이블을 추가한다."""
    op.create_table(
        "change_requests",
        sa.Column("request_id", sa.String(36), primary_key=True),
        sa.Column(
            "task_id",
            sa.String(36),
            sa.ForeignKey("tasks.task_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("original_requirement", sa.Text(), nullable=False),
        sa.Column("proposed_change", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("impact", sa.Text(), nullable=False),
        sa.Column("alternatives", sa.Text(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.Column("decided_at", sa.DateTime(), nullable=True),
        sa.Column("follow_up", sa.String(24), nullable=True),
        sa.Column("follow_up_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint(
            "length(trim(original_requirement)) > 0 AND length(trim(proposed_change)) > 0 "
            "AND length(trim(reason)) > 0 AND length(trim(impact)) > 0",
            name="ck_change_requests_required_text",
        ),
        sa.CheckConstraint(
            "(status = 'pending' AND decided_at IS NULL) OR "
            "(status IN ('approved', 'denied') AND decided_at IS NOT NULL)",
            name="ck_change_requests_decision",
        ),
        sa.CheckConstraint(
            "(follow_up IS NULL AND follow_up_at IS NULL) OR "
            "(status = 'denied' AND follow_up IS NOT NULL "
            "AND follow_up IN ('explore_alternatives', 'pm_replan', 'stop') "
            "AND follow_up_at IS NOT NULL)",
            name="ck_change_requests_follow_up",
        ),
    )
    op.create_index("ix_change_requests_task_id", "change_requests", ["task_id"])
    # 거절 후 사용자 선택을 기다리는 동안에도 열린 요청으로 본다.
    op.create_index(
        "uq_change_requests_open_task",
        "change_requests",
        ["task_id"],
        unique=True,
        sqlite_where=sa.text("status = 'pending' OR (status = 'denied' AND follow_up IS NULL)"),
    )


def downgrade() -> None:
    """요구사항 변경 요청과 사용자 결정 기록을 제거한다."""
    op.drop_table("change_requests")
