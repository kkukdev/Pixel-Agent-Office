from sqlalchemy import text

from app.database import engine
from app.projects.repository_settings import AllowedRepository
from app.tasks.task_repository import insert_review_task


def record_pull_request_delivery(
    *,
    delivery_id: str,
    repository: AllowedRepository,
    pull_number: int,
    head_sha: str,
    should_review: bool,
) -> None:
    """전달 ID를 기록하고 자동 리뷰가 필요하면 작업까지 한 트랜잭션으로 저장한다."""
    event = {
        "delivery_id": delivery_id,
        "repo_id": repository.repo_id,
        "installation_id": repository.installation_id,
        "pull_number": pull_number,
        "head_sha": head_sha,
    }
    with engine.begin() as connection:
        receipt = connection.execute(
            text("""
                INSERT INTO github_webhook_deliveries
                    (delivery_id, repo_id, installation_id, pull_number, head_sha)
                VALUES (:delivery_id, :repo_id, :installation_id, :pull_number, :head_sha)
                ON CONFLICT (delivery_id) DO NOTHING
                RETURNING delivery_id
            """),
            event,
        ).scalar_one_or_none()
        if receipt is None or not should_review:
            return

        policy = repository.auto_review
        policy_version, policy_snapshot = policy.snapshot()
        versioned_event = {**event, "policy_version": policy_version}
        # 전달 이력을 삽입한 쓰기 트랜잭션에서 같은 HEAD와 정책의 작업을 확인한다.
        exists = connection.execute(
            text("""
                SELECT 1 FROM github_webhook_deliveries
                WHERE repo_id = :repo_id AND pull_number = :pull_number
                    AND head_sha = :head_sha AND policy_version = :policy_version
            """),
            versioned_event,
        ).scalar_one_or_none()
        if exists is not None:
            return

        task_id = insert_review_task(
            connection, repository.repo_id, pull_number, permission_mode=policy.permission_mode,
        )
        connection.execute(
            text("""
                UPDATE github_webhook_deliveries
                SET task_id = :task_id, policy_version = :policy_version, policy_snapshot = :policy_snapshot
                WHERE delivery_id = :delivery_id
            """),
            {**versioned_event, "task_id": task_id, "policy_snapshot": policy_snapshot},
        )
