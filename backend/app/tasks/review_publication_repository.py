from sqlalchemy import text
from sqlalchemy.engine import RowMapping

from app.database import engine
from app.projects.repository_settings import AllowedRepository
from app.tasks.task_repository import ClaimedReviewTask, ReviewLeaseLostError


def snapshot_review_publication(task: ClaimedReviewTask, repository: AllowedRepository) -> RowMapping:
    """실행 시작 시 사용한 게시 모드와 App 설치를 복구 시에도 재사용한다."""
    with engine.begin() as connection:
        connection.execute(text("""
            INSERT INTO github_review_publications (task_id, mode, installation_id)
            SELECT task_id, :mode, :installation_id FROM tasks
            WHERE task_id = :task_id AND status = 'running' AND lease_token = :lease_token
                AND lease_expires_at > unixepoch()
            ON CONFLICT (task_id) DO NOTHING
        """), {
            "task_id": task.task_id,
            "mode": repository.review_publish_mode,
            "installation_id": repository.installation_id,
            "lease_token": task.lease_token,
        })
        snapshot = connection.execute(text("""
            SELECT publication.mode, publication.installation_id, publication.base_sha,
                publication.head_sha, publication.prepared_markdown
            FROM github_review_publications AS publication
            JOIN tasks ON tasks.task_id = publication.task_id
            WHERE tasks.task_id = :task_id AND tasks.status = 'running' AND tasks.lease_token = :lease_token
                AND tasks.lease_expires_at > unixepoch()
        """), {"task_id": task.task_id, "lease_token": task.lease_token}).mappings().one_or_none()
        if snapshot is None:
            raise ReviewLeaseLostError("리뷰 게시 정책을 저장할 실행 임대가 없습니다.")
        return snapshot


def save_review_publication_commits(task: ClaimedReviewTask, *, base_sha: str, head_sha: str) -> None:
    """내부 전용 리뷰에서도 후속 수동 게시 검증에 사용할 base/head 커밋 SHA를 보존한다."""
    with engine.begin() as connection:
        updated = connection.execute(text("""
            UPDATE github_review_publications
            SET base_sha = COALESCE(base_sha, :base_sha),
                head_sha = COALESCE(head_sha, :head_sha)
            WHERE task_id = :task_id AND EXISTS (
                SELECT 1 FROM tasks WHERE task_id = :task_id AND status = 'running'
                    AND lease_token = :lease_token AND lease_expires_at > unixepoch()
            )
            RETURNING task_id
        """), {
            "task_id": task.task_id,
            "base_sha": base_sha,
            "head_sha": head_sha,
            "lease_token": task.lease_token,
        }).scalar_one_or_none()
        if updated is None:
            raise ReviewLeaseLostError("리뷰 커밋 정보를 저장할 실행 임대가 없습니다.")


def prepare_review_publication(task: ClaimedReviewTask, *, base_sha: str, head_sha: str, report: str) -> None:
    """외부 요청 전에 보고서와 검토한 커밋을 저장해 중단 후 같은 결과를 복구한다."""
    with engine.begin() as connection:
        prepared = connection.execute(text("""
            UPDATE github_review_publications
            SET base_sha = :base_sha, head_sha = :head_sha, prepared_markdown = :report
            WHERE task_id = :task_id AND prepared_markdown IS NULL AND EXISTS (
                SELECT 1 FROM tasks WHERE task_id = :task_id AND status = 'running'
                    AND lease_token = :lease_token AND lease_expires_at > unixepoch()
            )
            RETURNING task_id
        """), {
            "task_id": task.task_id,
            "base_sha": base_sha,
            "head_sha": head_sha,
            "report": report,
            "lease_token": task.lease_token,
        }).scalar_one_or_none()
        if prepared is None:
            raise ReviewLeaseLostError("리뷰 결과를 게시용으로 저장할 실행 임대가 없습니다.")
