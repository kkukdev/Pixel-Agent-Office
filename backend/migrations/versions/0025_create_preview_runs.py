"""승인된 Preview 실행의 상태와 단일 호스트 슬롯 저장"""

import sqlalchemy as sa
from alembic import op


revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """기존 작업과 독립된 Preview 실행 기록과 동시성 제약 추가"""
    op.create_table(
        "preview_runs",
        sa.Column("run_id", sa.String(36), primary_key=True),
        sa.Column("task_id", sa.String(36), sa.ForeignKey("tasks.task_id"), nullable=False),
        sa.Column("project_id", sa.String(64), nullable=False),
        sa.Column("approval_json", sa.Text(), nullable=False),
        sa.Column("previous_run_id", sa.String(36), sa.ForeignKey("preview_runs.run_id"), unique=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("terminal_status", sa.String(16)),
        sa.Column("created_at", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.Integer()),
        sa.Column("built_at", sa.Integer()),
        sa.Column("ready_at", sa.Integer()),
        sa.Column("output_sha256", sa.String(64)),
        sa.CheckConstraint("status IN ('queued','building','checking','ready','stopping','stopped','expired','build_failed','health_failed')"),
    )
    # 중지 대기 중에도 슬롯을 보유하고, 재빌드 대기 건은 최대 한 건 허용
    op.execute("CREATE UNIQUE INDEX uq_preview_active ON preview_runs((1)) WHERE status IN ('building','checking','ready','stopping')")
    op.execute("CREATE UNIQUE INDEX uq_preview_queued ON preview_runs((1)) WHERE status = 'queued'")
    op.create_index("ix_preview_task", "preview_runs", ["task_id", "created_at"])


def downgrade() -> None:
    """실행 이력이 없는 경우에만 Preview 테이블 제거"""
    if op.get_bind().execute(sa.text("SELECT 1 FROM preview_runs LIMIT 1")).scalar():
        raise RuntimeError("Preview 실행 이력을 보존하려면 다운그레이드 전에 백업을 확인해 주세요.")
    op.drop_table("preview_runs")
