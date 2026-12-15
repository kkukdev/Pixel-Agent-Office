from typing import Literal
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.database import engine
from app.tasks.review_task_repository import (
    REVIEW_LEASE_SECONDS,
    ClaimedReviewTask,
    ReviewLeaseLostError,
    claim_next_review_task,
    claim_review_task,
    finish_review_task,
    get_review_checkpoint,
    requeue_expired_review_tasks,
    save_review_checkpoint,
)
from app.tasks.task_query_repository import (
    count_active_reviews,
    get_task,
    list_task_status_events,
    list_tasks,
    read_task_snapshot,
)
from app.tasks.tool_permissions import DEFAULT_PERMISSION_MODE, PermissionMode


CommandRoutingMode = Literal["direct", "orchestrated"]
InitialTaskStatus = Literal["queued", "waiting_dependencies"]


def _insert_task(
    connection: Connection,
    target_repo_id: int | None,
    *,
    permission_mode: PermissionMode = DEFAULT_PERMISSION_MODE,
    parent_task_id: str | None = None,
    status: InitialTaskStatus = "queued",
) -> str:
    """
    열려 있는 트랜잭션에 작업과 최초 상태 이력을 추가
    """
    task_id = str(uuid4())

    connection.execute(
        text("""
            INSERT INTO tasks (
                task_id,
                parent_task_id,
                target_repo_id,
                permission_mode,
                status
            )
            VALUES (
                :task_id,
                :parent_task_id,
                :target_repo_id,
                :permission_mode,
                :status
            )
        """),
        {
            "task_id": task_id,
            "parent_task_id": parent_task_id,
            "target_repo_id": target_repo_id,
            "permission_mode": permission_mode,
            "status": status,
        },
    )

    connection.execute(
        text("""
            INSERT INTO task_status_history (
                task_id,
                previous_status,
                status
            )
            VALUES (
                :task_id,
                NULL,
                :status
            )
        """),
        {
            "task_id": task_id,
            "status": status,
        },
    )

    return task_id


def create_review_task(
    target_repo_id: int,
    pull_number: int,
    *,
    permission_mode: PermissionMode = DEFAULT_PERMISSION_MODE,
) -> str:
    """
    작업, 최초 상태 이력, 리뷰 대상 PR을 한 트랜잭션에 저장
    """
    with engine.begin() as connection:
        return insert_review_task(connection, target_repo_id, pull_number, permission_mode=permission_mode)


def insert_review_task(
    connection: Connection,
    target_repo_id: int,
    pull_number: int,
    *,
    permission_mode: PermissionMode,
) -> str:
    """수동 등록과 웹훅이 같은 리뷰 작업 생성 방식을 사용한다."""
    task_id = _insert_task(connection, target_repo_id, permission_mode=permission_mode)
    connection.execute(
        text("""
            INSERT INTO github_review_runs (task_id, pull_number)
            VALUES (:task_id, :pull_number)
        """),
        {"task_id": task_id, "pull_number": pull_number},
    )
    return task_id


def create_command_task(
    *,
    role_id: str,
    routing_mode: CommandRoutingMode,
    instruction: str,
    target_repo_id: int | None,
    permission_mode: PermissionMode = DEFAULT_PERMISSION_MODE,
) -> str:
    """명령, 대기 작업, 최초 상태 이력을 한 트랜잭션에 저장한다."""
    with engine.begin() as connection:
        return insert_command_task(
            connection,
            role_id=role_id,
            routing_mode=routing_mode,
            instruction=instruction,
            target_repo_id=target_repo_id,
            permission_mode=permission_mode,
        )


def insert_command_task(
    connection: Connection,
    *,
    role_id: str,
    routing_mode: CommandRoutingMode,
    instruction: str,
    target_repo_id: int | None,
    permission_mode: PermissionMode,
    parent_task_id: str | None = None,
    status: InitialTaskStatus = "queued",
) -> str:
    """호출자가 연 트랜잭션에 독립 명령이나 계획의 하위 작업을 추가한다."""
    task_id = _insert_task(
        connection,
        target_repo_id,
        permission_mode=permission_mode,
        parent_task_id=parent_task_id,
        status=status,
    )
    connection.execute(
        text("""
            INSERT INTO task_commands (task_id, role_id, routing_mode, instruction)
            VALUES (:task_id, :role_id, :routing_mode, :instruction)
        """),
        {
            "task_id": task_id,
            "role_id": role_id,
            "routing_mode": routing_mode,
            "instruction": instruction,
        },
    )
    return task_id


def update_queued_task_priority(
    task_id: str,
    priority: int,
) -> Literal["updated", "not_found", "not_queued"]:
    """대기 중인 작업의 우선순위만 바꾸고 변경 결과를 반환한다."""
    with engine.begin() as connection:
        updated_task_id = connection.execute(
            text("""
                UPDATE tasks
                SET priority = :priority
                WHERE task_id = :task_id AND status = 'queued'
                RETURNING task_id
            """),
            {"task_id": task_id, "priority": priority},
        ).scalar_one_or_none()
        if updated_task_id is not None:
            return "updated"

        existing_task_id = connection.execute(
            text("SELECT task_id FROM tasks WHERE task_id = :task_id"),
            {"task_id": task_id},
        ).scalar_one_or_none()
        return "not_found" if existing_task_id is None else "not_queued"


__all__ = [
    "ClaimedReviewTask",
    "CommandRoutingMode",
    "InitialTaskStatus",
    "REVIEW_LEASE_SECONDS",
    "ReviewLeaseLostError",
    "claim_next_review_task",
    "claim_review_task",
    "count_active_reviews",
    "create_command_task",
    "create_review_task",
    "finish_review_task",
    "get_review_checkpoint",
    "get_task",
    "insert_command_task",
    "insert_review_task",
    "list_task_status_events",
    "list_tasks",
    "read_task_snapshot",
    "requeue_expired_review_tasks",
    "save_review_checkpoint",
    "update_queued_task_priority",
]
