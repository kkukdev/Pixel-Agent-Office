"""공통 작업 생성·우선순위 변경 및 리뷰/조회 저장소 호환 재노출 모듈"""

from typing import Literal
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.core.database import engine
from app.modules.research.search_settings import WebSearchMode
from app.modules.runtimes.contracts import RuntimeCommandChoice
from app.modules.orchestration.handoff_repository import PlanSnapshot, insert_plan_snapshot
from app.modules.orchestration.snapshot_qa_repository import enroll_snapshot_qa
from app.modules.reviews.review_task_repository import (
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
from app.modules.tasks.task_query_repository import (
    count_active_reviews,
    get_task,
    list_task_status_events,
    list_tasks,
    read_task_snapshot,
)
from app.modules.permissions.tool_permissions import DEFAULT_PERMISSION_MODE, PermissionMode


CommandRoutingMode = Literal["direct", "orchestrated"]
InitialTaskStatus = Literal["queued", "waiting_dependencies"]


def _insert_task(
    connection: Connection,
    target_repo_id: int | None,
    *,
    permission_mode: PermissionMode = DEFAULT_PERMISSION_MODE,
    web_search_mode: WebSearchMode | None = None,
    parent_task_id: str | None = None,
    status: InitialTaskStatus = "queued",
) -> str:
    """열려 있는 트랜잭션에 작업 기본 행과 최초 상태 이력 삽입"""
    task_id = str(uuid4())

    connection.execute(
        text("""
            INSERT INTO tasks (
                task_id,
                parent_task_id,
                target_repo_id,
                permission_mode,
                web_search_mode,
                status
            )
            VALUES (
                :task_id,
                :parent_task_id,
                :target_repo_id,
                :permission_mode,
                :web_search_mode,
                :status
            )
        """),
        {
            "task_id": task_id,
            "parent_task_id": parent_task_id,
            "target_repo_id": target_repo_id,
            "permission_mode": permission_mode,
            "web_search_mode": web_search_mode,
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
    web_search_mode: WebSearchMode | None = None,
) -> str:
    """작업·최초 상태 이력·PR 리뷰 대상을 단일 트랜잭션으로 저장"""
    with engine.begin() as connection:
        return insert_review_task(
            connection,
            target_repo_id,
            pull_number,
            permission_mode=permission_mode,
            web_search_mode=web_search_mode,
        )


def insert_review_task(
    connection: Connection,
    target_repo_id: int,
    pull_number: int,
    *,
    permission_mode: PermissionMode,
    web_search_mode: WebSearchMode | None = None,
) -> str:
    """수동 등록과 웹훅 공통으로 열려 있는 트랜잭션에 PR 리뷰 작업 행 추가"""
    task_id = _insert_task(
        connection,
        target_repo_id,
        permission_mode=permission_mode,
        web_search_mode=web_search_mode,
    )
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
    web_search_mode: WebSearchMode | None = None,
    runtime_choice: RuntimeCommandChoice | None = None,
    plan_snapshot: PlanSnapshot | None = None,
    snapshot_qa: bool = False,
) -> str:
    """역할 명령·대기 작업·최초 상태 이력을 단일 트랜잭션으로 저장"""
    with engine.begin() as connection:
        task_id = insert_command_task(
            connection,
            role_id=role_id,
            routing_mode=routing_mode,
            instruction=instruction,
            target_repo_id=target_repo_id,
            permission_mode=permission_mode,
            web_search_mode=web_search_mode,
            runtime_choice=runtime_choice,
        )
        if plan_snapshot is not None:
            insert_plan_snapshot(connection, task_id, plan_snapshot)
            if snapshot_qa:
                enroll_snapshot_qa(connection, task_id)
        return task_id


def insert_command_task(
    connection: Connection,
    *,
    role_id: str,
    routing_mode: CommandRoutingMode,
    instruction: str,
    target_repo_id: int | None,
    permission_mode: PermissionMode,
    web_search_mode: WebSearchMode | None = None,
    parent_task_id: str | None = None,
    status: InitialTaskStatus = "queued",
    runtime_choice: RuntimeCommandChoice | None = None,
) -> str:
    """호출자 트랜잭션에 독립 역할 명령 또는 PM 계획 하위 작업 행 삽입"""
    task_id = _insert_task(
        connection,
        target_repo_id,
        permission_mode=permission_mode,
        web_search_mode=web_search_mode,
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
    # 선택을 기록하기 전에 기존 API 레인이 해당 명령을 점유하지 않도록 함께 저장
    if runtime_choice is not None:
        connection.execute(text("""
            INSERT INTO task_runtime_choices (task_id, choice_json) VALUES (:task_id, :choice)
        """), {"task_id": task_id, "choice": runtime_choice.model_dump_json()})
    return task_id


def update_queued_task_priority(
    task_id: str,
    priority: int,
) -> Literal["updated", "not_found", "not_queued"]:
    """대기(`queued`) 상태인 작업에 한해 우선순위 갱신 및 결과 상태 반환"""
    with engine.begin() as connection:
        # UPDATE 조건에 status = 'queued'를 포함해 실행 전환 경합 시 오갱신 방지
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
