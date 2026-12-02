"""Store external execution reservations and confirmed result IDs."""

import sqlalchemy as sa
from alembic import op


revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """외부 쓰기 요청의 예약과 확인된 결과를 같은 레코드에 보관한다."""
    op.create_table(
        "external_executions",
        sa.Column("execution_id", sa.String(36), primary_key=True),
        sa.Column("task_id", sa.String(36), sa.ForeignKey("tasks.task_id"), nullable=False),
        sa.Column("target_repo_id", sa.BigInteger(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("operation_key", sa.Text(), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=True),
        sa.Column("reserved_at", sa.Integer(), nullable=False, server_default=sa.text("(unixepoch())")),
        sa.Column("confirmed_at", sa.Integer(), nullable=True),
        sa.UniqueConstraint("target_repo_id", "action", "operation_key", name="uq_external_execution_operation"),
        sa.CheckConstraint(
            "length(trim(action)) > 0 AND length(trim(operation_key)) > 0",
            name="ck_external_execution_operation",
        ),
        sa.CheckConstraint(
            "(external_id IS NULL AND confirmed_at IS NULL) OR "
            "(external_id IS NOT NULL AND length(trim(external_id)) > 0 AND confirmed_at IS NOT NULL)",
            name="ck_external_execution_confirmation",
        ),
    )


def downgrade() -> None:
    """중복 실행을 막는 이력이 남아 있으면 테이블 삭제를 막는다."""
    if op.get_bind().execute(sa.text("SELECT 1 FROM external_executions LIMIT 1")).scalar():
        raise RuntimeError("외부 실행 기록이 있어 이전 스키마로 되돌릴 수 없습니다.")
    op.drop_table("external_executions")
