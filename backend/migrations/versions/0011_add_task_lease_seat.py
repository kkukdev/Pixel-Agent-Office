"""Record the seat occupied by an active task lease."""

import sqlalchemy as sa
from alembic import op


revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """현재 임대가 점유한 좌석의 배치를 기록할 열을 추가한다."""
    op.add_column("tasks", sa.Column("lease_seat", sa.Text(), nullable=True))


def downgrade() -> None:
    """임대에 기록된 좌석 배치 열을 제거한다."""
    op.drop_column("tasks", "lease_seat")
