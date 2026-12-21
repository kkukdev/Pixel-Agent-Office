"""GitHub 웹훅 전달 이력 멱등 저장 및 자동 PR 리뷰 중복 등록 방지 저장소 모듈"""

from typing import Literal

from sqlalchemy import text

from app.core.database import engine
from app.modules.projects.repository_settings import AllowedRepository
from app.modules.tasks.task_repository import insert_review_task


WebhookDeliveryOutcome = Literal["queued", "duplicate_delivery", "policy_skipped", "duplicate_head"]


def record_pull_request_delivery(
    *,
    delivery_id: str,
    repository: AllowedRepository,
    pull_number: int,
    head_sha: str,
    should_review: bool,
) -> tuple[WebhookDeliveryOutcome, str | None]:
    """웹훅 전달 ID 기록 및 동일 HEAD·정책 중복 제외 후 자동 PR 리뷰 작업 단일 트랜잭션 생성

    Returns:
        `(처리 결과 코드, 생성된 작업 ID 또는 None)` 튜플
    """
    event = {
        "delivery_id": delivery_id,
        "repo_id": repository.repo_id,
        "installation_id": repository.installation_id,
        "pull_number": pull_number,
        "head_sha": head_sha,
    }
    with engine.begin() as connection:
        # ON CONFLICT DO NOTHING으로 동일 X-GitHub-Delivery 재전송 차단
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
        if receipt is None:
            return "duplicate_delivery", None
        if not should_review:
            return "policy_skipped", None

        policy = repository.auto_review
        policy_version, policy_snapshot = policy.snapshot()
        versioned_event = {**event, "policy_version": policy_version}
        # 전달 이력을 삽입한 동일 쓰기 트랜잭션에서 같은 HEAD·정책 버전의 기존 리뷰 존재 여부 확인
        exists = connection.execute(
            text("""
                SELECT 1 FROM github_webhook_deliveries
                WHERE repo_id = :repo_id AND pull_number = :pull_number
                    AND head_sha = :head_sha AND policy_version = :policy_version
            """),
            versioned_event,
        ).scalar_one_or_none()
        if exists is not None:
            return "duplicate_head", None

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
        return "queued", task_id
