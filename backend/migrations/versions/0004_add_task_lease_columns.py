"""add task lease columns

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-29 21:49:12.917441

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = '0004'
down_revision: Union[str, Sequence[str], None] = '0003'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """작업 임대 토큰과 UTC Unix 초 단위 만료 시각을 추가"""
    op.add_column("tasks", sa.Column("lease_token", sa.String(36), nullable=True))
    op.add_column("tasks", sa.Column("lease_expires_at", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    """작업 임대 열을 제거"""
    op.drop_column("tasks", "lease_expires_at")
    op.drop_column("tasks", "lease_token")
