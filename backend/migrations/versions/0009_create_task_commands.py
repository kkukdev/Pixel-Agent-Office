"""Store role-directed and PM commands as tasks."""

import sqlalchemy as sa
from alembic import op


revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """저장소 없는 작업을 허용하고 명령의 역할, 경로, 본문을 저장한다."""
    with op.batch_alter_table("tasks") as batch:
        batch.alter_column("target_repo_id", existing_type=sa.BigInteger(), nullable=True)

    op.create_table(
        "task_commands",
        sa.Column(
            "task_id",
            sa.String(36),
            sa.ForeignKey("tasks.task_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("role_id", sa.Text(), nullable=False),
        sa.Column("routing_mode", sa.String(12), nullable=False),
        sa.Column("instruction", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "routing_mode = 'direct' OR (routing_mode = 'orchestrated' AND role_id = 'pm')",
            name="ck_task_commands_routing_mode",
        ),
        sa.CheckConstraint("length(trim(instruction)) > 0", name="ck_task_commands_instruction"),
    )


def downgrade() -> None:
    """저장된 명령의 손실을 방지한 뒤 기존 작업 스키마로 되돌린다."""
    connection = op.get_bind()
    has_commands = connection.execute(sa.text("SELECT 1 FROM task_commands LIMIT 1")).scalar()
    has_unscoped_tasks = connection.execute(
        sa.text("SELECT 1 FROM tasks WHERE target_repo_id IS NULL LIMIT 1")
    ).scalar()
    if has_commands or has_unscoped_tasks:
        raise RuntimeError("저장된 명령이나 저장소 없는 작업이 있어 이전 스키마로 되돌릴 수 없습니다.")

    op.drop_table("task_commands")
    with op.batch_alter_table("tasks") as batch:
        batch.alter_column("target_repo_id", existing_type=sa.BigInteger(), nullable=False)
