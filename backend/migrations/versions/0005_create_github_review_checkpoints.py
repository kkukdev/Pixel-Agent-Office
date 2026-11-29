"""create github review checkpoints

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-29 22:49:01.853277

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = '0005'
down_revision: Union[str, Sequence[str], None] = '0004'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """
    리뷰 부분별 입력 해시와 완료 응답을 저장할 테이블을 추가
    """
    op.create_table(
        "github_review_checkpoints",
        sa.Column(
            "task_id",
            sa.String(36),
            sa.ForeignKey("github_review_runs.task_id", ondelete="CASCADE"),
            nullable=False,
        ),
        # 0은 단일 diff 리뷰, 1부터는 파일별 변경을 나눈 리뷰 묶음
        sa.Column("part_index", sa.Integer(), nullable=False),
        sa.Column("input_fingerprint", sa.String(64), nullable=False),
        sa.Column("result_markdown", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("task_id", "part_index"),
        sa.CheckConstraint(
            "part_index >= 0",
            name="ck_github_review_checkpoints_part_index",
        ),
        sa.CheckConstraint(
            "length(input_fingerprint) = 64",
            name="ck_github_review_checkpoints_fingerprint_length",
        ),
    )


def downgrade() -> None:
    """
    체크포인트 테이블과 저장된 부분별 응답을 제거
    """
    op.drop_table("github_review_checkpoints")