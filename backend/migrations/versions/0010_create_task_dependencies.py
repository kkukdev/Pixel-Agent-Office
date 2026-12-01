"""Store prerequisite relationships between planned tasks."""

import sqlalchemy as sa
from alembic import op


revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """하위 작업 조회용 인덱스와 선행 작업 관계 테이블을 추가한다."""
    op.create_index("ix_tasks_parent_task_id", "tasks", ["parent_task_id"])
    op.create_table(
        "task_dependencies",
        sa.Column("task_id", sa.String(36), sa.ForeignKey("tasks.task_id"), primary_key=True),
        sa.Column(
            "prerequisite_task_id",
            sa.String(36),
            sa.ForeignKey("tasks.task_id"),
            primary_key=True,
        ),
        sa.CheckConstraint("task_id != prerequisite_task_id", name="ck_task_dependencies_not_self"),
    )
    op.create_index(
        "ix_task_dependencies_prerequisite_task_id",
        "task_dependencies",
        ["prerequisite_task_id"],
    )


def downgrade() -> None:
    """저장된 작업 계획이 없을 때 선행 작업 관계 테이블과 인덱스를 제거한다."""
    connection = op.get_bind()
    has_plan = connection.execute(sa.text("""
        SELECT 1
        FROM tasks AS child
        JOIN task_commands AS parent ON parent.task_id = child.parent_task_id
        WHERE parent.routing_mode = 'orchestrated'
        LIMIT 1
    """)).scalar()
    if has_plan:
        raise RuntimeError("저장된 하위 작업이 있어 이전 스키마로 되돌릴 수 없습니다.")

    op.drop_index("ix_task_dependencies_prerequisite_task_id", table_name="task_dependencies")
    op.drop_table("task_dependencies")
    op.drop_index("ix_tasks_parent_task_id", table_name="tasks")
