"""Workspace 산출물의 접근 범위·파일 무결성·보관 메타데이터 추가"""

import sqlalchemy as sa
from alembic import op


revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """기존 스냅샷과 Preview 이력을 보존하고 파일 메타데이터만 추가"""
    op.create_table(
        "workspace_artifacts",
        sa.Column("artifact_id", sa.String(36), primary_key=True),
        sa.Column("project_id", sa.String(64), nullable=False),
        sa.Column("task_id", sa.String(36), sa.ForeignKey("tasks.task_id"), nullable=False),
        sa.Column("source_key", sa.String(64), unique=True, nullable=False),
        sa.Column("source_json", sa.Text(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.Integer(), nullable=False),
        sa.CheckConstraint("size_bytes BETWEEN 0 AND 1048576", name="ck_workspace_artifact_size"),
        sa.CheckConstraint("expires_at > created_at", name="ck_workspace_artifact_expiry"),
    )
    # 목록은 작업 범위로 제한하고 만료 정리는 만료 시각 기준으로 수행
    op.create_index("ix_workspace_artifact_task", "workspace_artifacts", ["project_id", "task_id", "created_at"])
    op.create_index("ix_workspace_artifact_expiry", "workspace_artifacts", ["expires_at"])


def downgrade() -> None:
    """파일이 있는 이력의 메타데이터 유실 방지"""
    if op.get_bind().execute(sa.text("SELECT 1 FROM workspace_artifacts LIMIT 1")).scalar():
        raise RuntimeError("산출물 이력이 남아 있는 동안 메타데이터 테이블을 제거할 수 없습니다.")
    op.drop_table("workspace_artifacts")
