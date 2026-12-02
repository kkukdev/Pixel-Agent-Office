"""Store webhook receipts and deduplicate automatic PR reviews."""

import sqlalchemy as sa
from alembic import op


revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """웹훅 전달 ID와 자동 리뷰에 사용한 저장소·HEAD·정책을 함께 기록한다."""
    op.create_table(
        "github_webhook_deliveries",
        sa.Column("delivery_id", sa.String(36), primary_key=True),
        sa.Column("repo_id", sa.BigInteger(), nullable=False),
        sa.Column("installation_id", sa.BigInteger(), nullable=False),
        sa.Column("pull_number", sa.BigInteger(), nullable=False),
        sa.Column("head_sha", sa.String(40), nullable=False),
        sa.Column("policy_version", sa.String(64), nullable=True),
        sa.Column("policy_snapshot", sa.Text(), nullable=True),
        sa.Column("task_id", sa.String(36), sa.ForeignKey("github_review_runs.task_id"), unique=True, nullable=True),
        sa.Column("received_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.UniqueConstraint("repo_id", "pull_number", "head_sha", "policy_version", name="uq_github_review_policy_head"),
        sa.CheckConstraint(
            "(task_id IS NULL AND policy_version IS NULL AND policy_snapshot IS NULL) OR "
            "(task_id IS NOT NULL AND policy_version IS NOT NULL AND policy_snapshot IS NOT NULL)",
            name="ck_github_delivery_review_snapshot",
        ),
    )


def downgrade() -> None:
    """웹훅 이력이 비어 있을 때 이전 스키마로 되돌린다."""
    if op.get_bind().execute(sa.text("SELECT 1 FROM github_webhook_deliveries LIMIT 1")).scalar():
        raise RuntimeError("저장된 GitHub 웹훅 이력이 있어 이전 스키마로 되돌릴 수 없습니다.")
    op.drop_table("github_webhook_deliveries")
