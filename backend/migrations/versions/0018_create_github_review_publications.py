"""Track review publication policy, prepared output and posting outcome."""

import sqlalchemy as sa
from alembic import op


revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """게시 모드와 게시에 사용한 커밋, 외부 결과를 리뷰 작업 별로 보존한다."""
    op.create_table(
        "github_review_publications",
        sa.Column("task_id", sa.String(36), sa.ForeignKey("github_review_runs.task_id"), primary_key=True),
        sa.Column("mode", sa.String(), nullable=False),
        sa.Column("installation_id", sa.BigInteger(), nullable=False),
        sa.Column("base_sha", sa.String(40), nullable=True),
        sa.Column("head_sha", sa.String(40), nullable=True),
        sa.Column("prepared_markdown", sa.Text(), nullable=True),
        sa.Column("github_url", sa.Text(), nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.CheckConstraint("mode IN ('internal', 'github', 'both')", name="ck_review_publish_mode"),
        sa.CheckConstraint("github_url IS NULL OR error_code IS NULL", name="ck_review_publish_outcome"),
    )


def downgrade() -> None:
    """게시 이력이 있으면 결과와 복구에 쓰이는 정보의 삭제를 막는다."""
    if op.get_bind().execute(sa.text("SELECT 1 FROM github_review_publications LIMIT 1")).scalar():
        raise RuntimeError("리뷰 게시 기록이 있어 이전 스키마로 되돌릴 수 없습니다.")
    op.drop_table("github_review_publications")
