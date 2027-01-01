"""작업 접수 시 확정한 런타임 선택 및 공급자가 알려준 한도 갱신 시각 저장"""

import sqlalchemy as sa
from alembic import op


revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """기존 명령 행을 유지하고 새 선택을 별도 행으로 연결"""
    op.create_table(
        "task_runtime_choices",
        sa.Column("task_id", sa.String(36), sa.ForeignKey("task_commands.task_id"), primary_key=True),
        sa.Column("choice_json", sa.Text(), nullable=False),
        sa.CheckConstraint("json_valid(choice_json)", name="ck_task_runtime_choices_json"),
    )
    op.add_column("runtime_runs", sa.Column("quota_reset_at", sa.Integer(), nullable=True))


def downgrade() -> None:
    """등록된 선택과 한도 안내가 남은 DB의 데이터 손실 방지"""
    bind = op.get_bind()
    if bind.execute(sa.text("SELECT 1 FROM task_runtime_choices LIMIT 1")).scalar() or bind.execute(
        sa.text("SELECT 1 FROM runtime_runs WHERE quota_reset_at IS NOT NULL LIMIT 1"),
    ).scalar():
        raise RuntimeError("런타임 선택 또는 한도 갱신 기록이 있어 이전 스키마로 되돌릴 수 없습니다.")
    op.drop_column("runtime_runs", "quota_reset_at")
    op.drop_table("task_runtime_choices")
