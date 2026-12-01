"""Record the model used by an active task lease."""

import sqlalchemy as sa
from alembic import op


revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """기존 작업을 유지하면서 임대에 모델 ID를 기록할 열을 추가한다."""
    op.add_column("tasks", sa.Column("lease_model", sa.Text(), nullable=True))


def downgrade() -> None:
    """임대 모델 열을 제거한다."""
    op.drop_column("tasks", "lease_model")
