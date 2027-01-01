"""Preview 실행별 읽기 전용 콘솔 이벤트 저장"""

import sqlalchemy as sa
from alembic import op


revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """기존 상태를 최초 관측값으로 보존하고 이후 변경에 재생 커서 부여"""
    op.create_table(
        "preview_console_events",
        sa.Column("seq", sa.Integer(), primary_key=True),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("preview_runs.run_id"), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("diagnostic", sa.String(32)),
        sa.Column("observed_at", sa.Integer(), nullable=False),
        sqlite_autoincrement=True,
    )
    op.create_index("ix_preview_console_run_seq", "preview_console_events", ["run_id", "seq"])
    op.execute("""
        INSERT INTO preview_console_events (run_id, status, observed_at)
        SELECT run_id, status, unixepoch() FROM preview_runs ORDER BY rowid
    """)


def downgrade() -> None:
    """별도 전이 이력이 기록된 경우 다운그레이드 차단"""
    if op.get_bind().execute(sa.text("""
        SELECT 1 FROM preview_console_events GROUP BY run_id HAVING count(*) > 1 OR count(diagnostic) > 0 LIMIT 1
    """)).scalar():
        raise RuntimeError("Preview 콘솔 전이 이력이 남아 있습니다.")
    op.drop_table("preview_console_events")
