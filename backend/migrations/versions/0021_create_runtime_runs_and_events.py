"""기존 작업에 런타임 실행 스냅샷과 순서 있는 내부 이벤트 저장소 추가"""

import sqlalchemy as sa
from alembic import op


revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """기존 큐 행 변경 없이 논리 실행과 시도별 이벤트 테이블 생성"""
    op.create_table(
        "runtime_runs",
        sa.Column("run_id", sa.String(36), primary_key=True),
        sa.Column("task_id", sa.String(36), sa.ForeignKey("tasks.task_id"), nullable=False),
        sa.Column("attempt_id", sa.String(36), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("lease_binding", sa.String(64), nullable=False),
        sa.Column("profile_id", sa.String(64), nullable=False),
        sa.Column("runtime", sa.String(24), nullable=False),
        sa.Column("selection_mode", sa.String(12), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("last_seq", sa.Integer(), nullable=False),
        sa.Column("error_code", sa.String(32), nullable=True),
        sa.Column("created_at", sa.Integer(), nullable=False, server_default=sa.text("(unixepoch())")),
        sa.Column("updated_at", sa.Integer(), nullable=False, server_default=sa.text("(unixepoch())")),
        sa.UniqueConstraint("task_id", name="uq_runtime_runs_task"),
        sa.UniqueConstraint("attempt_id", name="uq_runtime_runs_attempt"),
        sa.CheckConstraint("attempt_number >= 1 AND last_seq >= attempt_number", name="ck_runtime_runs_sequence"),
        sa.CheckConstraint("length(lease_binding) = 64", name="ck_runtime_runs_lease_binding"),
        sa.CheckConstraint("runtime IN ('api', 'codex_cli', 'antigravity_cli', 'fixture')", name="ck_runtime_runs_kind"),
        sa.CheckConstraint("selection_mode IN ('legacy', 'manual', 'automatic')", name="ck_runtime_runs_selection"),
        sa.CheckConstraint(
            "status IN ('reserved', 'running', 'completed', 'failed', 'cancelled', 'timed_out')",
            name="ck_runtime_runs_status",
        ),
        sa.CheckConstraint(
            "(status IN ('failed', 'timed_out')) = (error_code IS NOT NULL)", name="ck_runtime_runs_error",
        ),
    )
    op.create_table(
        "runtime_events",
        sa.Column("run_id", sa.String(36), sa.ForeignKey("runtime_runs.run_id"), primary_key=True),
        sa.Column("seq", sa.Integer(), primary_key=True),
        # 현재 시도 포인터가 교체되어도 이전 시도 단위로 이벤트를 조회할 수 있게 보존
        sa.Column("attempt_id", sa.String(36), nullable=False),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("error_code", sa.String(32), nullable=True),
        sa.Column("created_at", sa.Integer(), nullable=False, server_default=sa.text("(unixepoch())")),
        sa.CheckConstraint("seq >= 1", name="ck_runtime_events_seq"),
        sa.CheckConstraint(
            "kind IN ('reserved', 'started', 'progress', 'completed', 'failed', 'cancelled', 'timed_out')",
            name="ck_runtime_events_kind",
        ),
        sa.CheckConstraint(
            "(kind IN ('failed', 'timed_out')) = (error_code IS NOT NULL)", name="ck_runtime_events_error",
        ),
    )


def downgrade() -> None:
    """실행 이력이 보관된 상태에서의 데이터 손실 방지"""
    if op.get_bind().execute(sa.text("SELECT 1 FROM runtime_runs LIMIT 1")).scalar():
        raise RuntimeError("런타임 실행 이력이 있어 이전 스키마로 되돌릴 수 없습니다.")
    op.drop_table("runtime_events")
    op.drop_table("runtime_runs")
