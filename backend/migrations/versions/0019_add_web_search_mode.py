"""Add optional web_search_mode to tasks and research_schedules"""

import sqlalchemy as sa
from alembic import op


revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """작업과 정기 리서치 예약에 웹 검색 모드(auto/on/off 또는 역할 기본값 NULL) 컬럼 추가"""
    op.add_column(
        "tasks",
        sa.Column(
            "web_search_mode",
            sa.String(16),
            sa.CheckConstraint(
                "web_search_mode IS NULL OR web_search_mode IN ('auto', 'on', 'off')",
                name="ck_tasks_web_search_mode",
            ),
            nullable=True,
        ),
    )
    op.add_column(
        "research_schedules",
        sa.Column(
            "web_search_mode",
            sa.String(16),
            sa.CheckConstraint(
                "web_search_mode IS NULL OR web_search_mode IN ('auto', 'on', 'off')",
                name="ck_research_schedules_web_search_mode",
            ),
            nullable=True,
        ),
    )


def downgrade() -> None:
    """웹 검색 모드 값이 저장된 레코드가 없을 때 컬럼 제거"""
    bind = op.get_bind()
    if bind.execute(sa.text("SELECT 1 FROM tasks WHERE web_search_mode IS NOT NULL LIMIT 1")).scalar():
        raise RuntimeError("웹 검색 모드가 지정된 작업이 있어 이전 스키마로 되돌릴 수 없습니다.")
    if bind.execute(
        sa.text("SELECT 1 FROM research_schedules WHERE web_search_mode IS NOT NULL LIMIT 1")
    ).scalar():
        raise RuntimeError("웹 검색 모드가 지정된 리서치 예약이 있어 이전 스키마로 되돌릴 수 없습니다.")
    op.drop_column("research_schedules", "web_search_mode")
    op.drop_column("tasks", "web_search_mode")
