"""Add optional search_trace_json column to tasks"""

import sqlalchemy as sa
from alembic import op


revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """작업 테이블에 다회전 웹 검색 조사 과정 요약 JSON 컬럼 추가"""
    op.add_column(
        "tasks",
        sa.Column("search_trace_json", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    """작업 테이블에서 웹 검색 조사 과정 요약 JSON 컬럼 제거"""
    op.drop_column("tasks", "search_trace_json")
