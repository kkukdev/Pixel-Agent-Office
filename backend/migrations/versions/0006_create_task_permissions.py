"""Create task permission requests and grants."""

import sqlalchemy as sa
from alembic import op


revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """작업별 권한 요청 이력과 임시 권한의 만료 시각을 저장한다."""
    op.create_table(
        "permission_requests",
        sa.Column("request_id", sa.String(36), primary_key=True),
        sa.Column(
            "task_id",
            sa.String(36),
            sa.ForeignKey("tasks.task_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("tool_action", sa.String(128), nullable=False),
        sa.Column("resource_repo_id", sa.BigInteger(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.Column("decided_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint("resource_repo_id > 0", name="ck_permission_requests_resource_repo_id"),
        sa.CheckConstraint("length(trim(reason)) > 0", name="ck_permission_requests_reason"),
        sa.CheckConstraint(
            "(status = 'pending' AND decided_at IS NULL) OR "
            "(status IN ('approved', 'denied') AND decided_at IS NOT NULL)",
            name="ck_permission_requests_decision",
        ),
    )
    op.create_index("ix_permission_requests_task_id", "permission_requests", ["task_id"])
    op.create_index(
        "uq_permission_requests_pending_scope",
        "permission_requests",
        ["task_id", "tool_action", "resource_repo_id"],
        unique=True,
        sqlite_where=sa.text("status = 'pending'"),
    )

    op.create_table(
        "task_grants",
        # 승인된 요청의 작업·도구 행동·저장소 범위를 요청 ID로 참조한다.
        sa.Column(
            "request_id",
            sa.String(36),
            sa.ForeignKey("permission_requests.request_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("granted_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.Column("expires_at", sa.DateTime(), nullable=True),
    )


def downgrade() -> None:
    """임시 권한과 권한 요청 이력을 제거한다."""
    op.drop_table("task_grants")
    op.drop_table("permission_requests")
