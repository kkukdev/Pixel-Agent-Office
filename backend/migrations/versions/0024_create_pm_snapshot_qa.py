"""고정 PM 계획의 QA 승인 단계와 검토별 자료·결과 저장"""

import sqlalchemy as sa
from alembic import op


revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """기존 DAG를 유지하고 QA에 명시적으로 참여한 계획에만 별도 상태 연결"""
    op.create_table(
        "pm_snapshot_qa",
        sa.Column("parent_task_id", sa.String(36), sa.ForeignKey("pm_plan_snapshots.parent_task_id"), primary_key=True),
        sa.Column("source_task_id", sa.String(36), sa.ForeignKey("tasks.task_id"), nullable=True),
        sa.Column("review_task_id", sa.String(36), sa.ForeignKey("tasks.task_id"), nullable=True),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("rework_count", sa.Integer(), nullable=False, server_default="0"),
        sa.CheckConstraint("rework_count BETWEEN 0 AND 2", name="ck_pm_qa_rework_count"),
        sa.CheckConstraint(
            "status IN ('waiting_source','waiting_evidence','reviewing','rework_requested',"
            "'awaiting_approval','approved','rejected','exhausted','failed')", name="ck_pm_qa_status",
        ),
    )
    op.create_table(
        "pm_snapshot_reviews",
        sa.Column("review_task_id", sa.String(36), sa.ForeignKey("tasks.task_id"), primary_key=True),
        sa.Column("parent_task_id", sa.String(36), sa.ForeignKey("pm_snapshot_qa.parent_task_id"), nullable=False),
        sa.Column("source_artifact_id", sa.String(36), sa.ForeignKey("pm_step_artifacts.artifact_id"), nullable=False, unique=True),
        sa.Column("evidence_json", sa.Text(), nullable=False),
        sa.Column("result_json", sa.Text(), nullable=True),
        sa.Column("submitted_at", sa.Integer(), nullable=False, server_default=sa.text("(unixepoch())")),
        sa.Column("decision", sa.String(7), nullable=True),
        sa.Column("decided_at", sa.Integer(), nullable=True),
        # 한 산출물의 승인 자료와 판정을 시도마다 새 행으로 보존
        sa.CheckConstraint("json_valid(evidence_json) AND (result_json IS NULL OR json_valid(result_json))", name="ck_pm_review_json"),
        sa.CheckConstraint(
            "(decision IS NULL AND decided_at IS NULL) OR "
            "(decision IS NOT NULL AND decision IN ('approve','reject') AND decided_at IS NOT NULL AND result_json IS NOT NULL)",
            name="ck_pm_review_decision",
        ),
    )


def downgrade() -> None:
    """승인 또는 검토 이력 손실 없이 되돌릴 수 있는 경우에만 테이블 제거"""
    if op.get_bind().execute(sa.text("SELECT 1 FROM pm_snapshot_qa LIMIT 1")).scalar():
        raise RuntimeError("스냅샷 QA 계획이 있어 이전 스키마로 되돌릴 수 없습니다.")
    op.drop_table("pm_snapshot_reviews")
    op.drop_table("pm_snapshot_qa")
