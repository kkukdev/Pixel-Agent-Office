"""스냅샷이 고정된 PM 계획의 산출물과 의존 단계 인계 테이블 추가"""

import sqlalchemy as sa
from alembic import op


revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """기존 계획을 보존하고 스냅샷과 완료 시도별 참조만 추가"""
    op.create_table(
        "pm_plan_snapshots",
        sa.Column("parent_task_id", sa.String(36), sa.ForeignKey("task_commands.task_id"), primary_key=True),
        sa.Column("project_id", sa.String(64), nullable=False),
        sa.Column("workspace_id", sa.String(128), nullable=False),
        sa.Column("snapshot_sha", sa.String(64), nullable=False),
        sa.CheckConstraint("length(snapshot_sha) IN (40, 64)", name="ck_pm_snapshot_length"),
    )
    op.create_table(
        "pm_step_artifacts",
        sa.Column("artifact_id", sa.String(36), primary_key=True),
        sa.Column("task_id", sa.String(36), sa.ForeignKey("tasks.task_id"), nullable=False, unique=True),
        sa.Column("run_id", sa.String(36), nullable=False),
        sa.Column("event_seq", sa.Integer(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        # 현재 시도 포인터가 아니라 완료 당시의 이벤트를 보존
        sa.ForeignKeyConstraint(["run_id", "event_seq"], ["runtime_events.run_id", "runtime_events.seq"]),
    )
    op.create_table(
        "pm_task_handoffs",
        sa.Column("message_id", sa.String(36), primary_key=True),
        sa.Column("parent_task_id", sa.String(36), sa.ForeignKey("pm_plan_snapshots.parent_task_id"), nullable=False),
        sa.Column("from_task_id", sa.String(36), sa.ForeignKey("pm_step_artifacts.task_id"), nullable=False),
        sa.Column("to_task_id", sa.String(36), nullable=False),
        # 한 DAG 간선에 완료 인계 한 건만 허용
        sa.ForeignKeyConstraint(["to_task_id", "from_task_id"], ["task_dependencies.task_id", "task_dependencies.prerequisite_task_id"]),
        sa.UniqueConstraint("to_task_id", "from_task_id", name="uq_pm_handoff_edge"),
    )


def downgrade() -> None:
    """인계가 연결된 계획이 남아 있으면 이전 스키마로 전환 차단"""
    if op.get_bind().execute(sa.text("SELECT 1 FROM pm_plan_snapshots LIMIT 1")).scalar():
        raise RuntimeError("스냅샷이 연결된 PM 계획 기록이 있어 이전 스키마로 되돌릴 수 없습니다.")
    op.drop_table("pm_task_handoffs")
    op.drop_table("pm_step_artifacts")
    op.drop_table("pm_plan_snapshots")
