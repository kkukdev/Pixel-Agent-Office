from collections.abc import Sequence
from typing import Literal
from uuid import uuid4

from sqlalchemy import bindparam, text
from sqlalchemy.engine import Connection, RowMapping
from dataclasses import dataclass

from app.database import engine
from app.tasks.permission_repository import expire_task_grants
from app.tasks.scheduler_settings import DEFAULT_MAX_CONCURRENT_TASKS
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


def create_task(target_repo_id: int) -> str:
    """
    작업과 최초 상태 이력을 저장하고 새 작업 ID를 반환

    - 작업과 최초 상태 이력을 같은 트랜잭션에 저장
    - 이력 저장이 실패하면 작업 삽입도 롤백
    - 두 행을 저장한 뒤 새 작업 ID를 반환
    """
    with engine.begin() as connection:
        task_id = _insert_task(connection, target_repo_id)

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
        task_id = _insert_task(connection, target_repo_id, permission_mode=permission_mode)

        connection.execute(
            text("""
                INSERT INTO github_review_runs (
                    task_id,
                    pull_number
                )
                VALUES (
                    :task_id,
                    :pull_number
                )
            """),
            {
                "task_id": task_id,
                "pull_number": pull_number,
            },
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


REVIEW_LEASE_SECONDS = 3600


@dataclass(frozen=True)
class ClaimedReviewTask:
    task_id: str
    target_repo_id: int
    pull_number: int
    lease_token: str
    permission_mode: PermissionMode


def claim_review_task(
    connection: Connection,
    task_id: str,
    *,
    max_concurrent_tasks: int = DEFAULT_MAX_CONCURRENT_TASKS,
    max_role_parallel_runs: int | None = None,
    model: str | None = None,
    max_model_parallel_runs: int | None = None,
) -> ClaimedReviewTask | None:
    """
    UUID로 지정한 대기 리뷰를 점유
    """
    return _claim_review_task(
        connection,
        task_id,
        (),
        max_concurrent_tasks=max_concurrent_tasks,
        max_role_parallel_runs=max_role_parallel_runs,
        model=model,
        max_model_parallel_runs=max_model_parallel_runs,
    )


def claim_next_review_task(
    connection: Connection,
    allowed_repo_ids: Sequence[int],
    *,
    max_concurrent_tasks: int = DEFAULT_MAX_CONCURRENT_TASKS,
    max_role_parallel_runs: int | None = None,
    model: str | None = None,
    max_model_parallel_runs: int | None = None,
) -> ClaimedReviewTask | None:
    """
    허용된 저장소의 대기 리뷰를 우선순위와 등록 시각에 따라 한 건 점유
    """
    if not allowed_repo_ids:
        return None

    return _claim_review_task(
        connection,
        None,
        allowed_repo_ids,
        max_concurrent_tasks=max_concurrent_tasks,
        max_role_parallel_runs=max_role_parallel_runs,
        model=model,
        max_model_parallel_runs=max_model_parallel_runs,
    )


def _claim_review_task(
    connection: Connection,
    task_id: str | None,
    allowed_repo_ids: Sequence[int],
    *,
    max_concurrent_tasks: int,
    max_role_parallel_runs: int | None,
    model: str | None,
    max_model_parallel_runs: int | None,
) -> ClaimedReviewTask | None:
    """전역·역할·모델 한도를 같은 UPDATE에서 확인하고 실행 임대를 기록한다."""
    lease_token = str(uuid4())
    task = connection.execute(
        text("""
            UPDATE tasks
            SET status = 'running',
                lease_token = :lease_token,
                lease_expires_at = unixepoch() + :lease_seconds,
                lease_model = :model
            WHERE task_id = COALESCE(
                :task_id,
                (
                    SELECT candidate.task_id
                    FROM tasks AS candidate
                    JOIN github_review_runs AS review
                        ON review.task_id = candidate.task_id
                    WHERE candidate.status = 'queued'
                        AND candidate.target_repo_id IN :allowed_repo_ids
                    ORDER BY candidate.priority DESC, candidate.created_at, candidate.task_id
                    LIMIT 1
                )
            )
                AND status = 'queued'
                AND (
                    -- 현재 PR 리뷰는 Developer 역할로 실행된다.
                    -- 모델 정보가 없는 기존 리뷰 임대도 해당 모델의 실행 수에 포함한다.
                    SELECT COUNT(*) < :max_concurrent_tasks
                        AND COUNT(active_review.task_id)
                            < COALESCE(:max_role_parallel_runs, :max_concurrent_tasks)
                        AND COUNT(CASE
                            WHEN active_review.task_id IS NOT NULL
                                AND (active_task.lease_model = :model OR active_task.lease_model IS NULL)
                            THEN 1
                        END) < COALESCE(:max_model_parallel_runs, :max_concurrent_tasks)
                    FROM tasks AS active_task
                    LEFT JOIN github_review_runs AS active_review
                        ON active_review.task_id = active_task.task_id
                    WHERE active_task.status = 'running'
                        AND active_task.lease_token IS NOT NULL
                        AND active_task.lease_expires_at > unixepoch()
                )
                AND EXISTS (
                    SELECT 1
                    FROM github_review_runs AS r
                    WHERE r.task_id = tasks.task_id
                )
            RETURNING task_id, target_repo_id, permission_mode
        """).bindparams(bindparam("allowed_repo_ids", expanding=True)),
        {
            "task_id": task_id,
            "allowed_repo_ids": allowed_repo_ids,
            "lease_token": lease_token,
            "lease_seconds": REVIEW_LEASE_SECONDS,
            "max_concurrent_tasks": max_concurrent_tasks,
            "max_role_parallel_runs": max_role_parallel_runs,
            "model": model,
            "max_model_parallel_runs": max_model_parallel_runs,
        },
    ).mappings().one_or_none()

    if task is None:
        return None

    task_id = task["task_id"]

    pull_number = connection.execute(
            text("""
                SELECT pull_number
                FROM github_review_runs
                WHERE task_id = :task_id
            """),
            {"task_id": task_id},
        ).scalar_one()

    connection.execute(
        text("""
            INSERT INTO task_status_history (
                task_id,
                previous_status,
                status
            )
            VALUES (
                :task_id,
                'queued',
                'running'
            )
        """),
        {
            "task_id": task_id,
        },
    )

    return ClaimedReviewTask(
        task_id=task_id,
        target_repo_id=task["target_repo_id"],
        pull_number=pull_number,
        lease_token=lease_token,
        permission_mode=task["permission_mode"],
    )


def finish_review_task(
    connection: Connection,
    task_id: str,
    *,
    lease_token: str,
    result_markdown: str | None = None,
    error_code: str | None = None,
) -> bool:
    """
    실행 중인 PR 리뷰의 최종 상태와 이력을 저장
    """
    if (result_markdown is None) == (error_code is None):
        raise ValueError("리뷰 결과와 오류 코드 중 하나만 지정해야 합니다.")

    status = "completed" if error_code is None else "failed"

    updated_task_id = connection.execute(
        text("""
            UPDATE tasks
            SET status = :status,
                result_markdown = :result_markdown,
                lease_token = NULL,
                lease_expires_at = NULL,
                lease_model = NULL,
                error_code = :error_code
            WHERE task_id = :task_id
                AND status = 'running'
                AND lease_token = :lease_token
                AND lease_expires_at > unixepoch()
                AND EXISTS (
                    SELECT 1
                    FROM github_review_runs AS r
                    WHERE r.task_id = tasks.task_id
                )
            RETURNING task_id
        """),
        {
            "task_id": task_id,
            "status": status,
            "result_markdown": result_markdown,
            "lease_token": lease_token,
            "error_code": error_code,
        },
    ).scalar_one_or_none()

    if updated_task_id is None:
        return False

    expire_task_grants(connection, task_id)
    connection.execute(
        text("""
            INSERT INTO task_status_history (
                task_id,
                previous_status,
                status
            )
            VALUES (
                :task_id,
                'running',
                :status
            )
        """),
        {
            "task_id": task_id,
            "status": status,
        },
    )

    return True


def requeue_expired_review_tasks(
    connection: Connection,
    allowed_repo_ids: Sequence[int],
) -> int:
    """
    임대가 만료된 PR 리뷰를 대기열로 돌리고 복구한 건수를 반환
    작업 상태와 상태 변경 이력은 호출자가 연 트랜잭션에 함께 기록
    """
    if not allowed_repo_ids:
        return 0

    task_ids = connection.execute(
        text("""
            UPDATE tasks
            SET status = 'queued',
                lease_token = NULL,
                lease_expires_at = NULL,
                lease_model = NULL
            WHERE status = 'running'
                AND lease_expires_at <= unixepoch()
                AND target_repo_id IN :allowed_repo_ids
                AND EXISTS (
                    SELECT 1
                    FROM github_review_runs AS review
                    WHERE review.task_id = tasks.task_id
                )
            RETURNING task_id
        """).bindparams(bindparam("allowed_repo_ids", expanding=True)),
        {"allowed_repo_ids": allowed_repo_ids},
    ).scalars().all()

    if task_ids:
        connection.execute(
            text("""
                INSERT INTO task_status_history (task_id, previous_status, status)
                VALUES (:task_id, 'running', 'queued')
            """),
            [{"task_id": task_id} for task_id in task_ids],
        )

    return len(task_ids)


class ReviewLeaseLostError(RuntimeError):
    """리뷰의 실행 임대가 만료됐거나 다른 워커로 넘어갔다."""


def get_review_checkpoint(
    connection: Connection,
    task: ClaimedReviewTask,
    *,
    part_index: int,
    input_fingerprint: str,
) -> str | None:
    """
    유효한 임대에서 같은 입력으로 저장된 리뷰 응답을 조회
    """
    row = connection.execute(
        text("""
            SELECT checkpoint.result_markdown
            FROM tasks AS t
            LEFT JOIN github_review_checkpoints AS checkpoint
                ON checkpoint.task_id = t.task_id
                AND checkpoint.part_index = :part_index
                AND checkpoint.input_fingerprint = :input_fingerprint
            WHERE t.task_id = :task_id
                AND t.status = 'running'
                AND t.lease_token = :lease_token
                AND t.lease_expires_at > unixepoch()
        """),
        {
            "task_id": task.task_id,
            "lease_token": task.lease_token,
            "part_index": part_index,
            "input_fingerprint": input_fingerprint,
        },
    ).one_or_none()

    if row is None:
        raise ReviewLeaseLostError("리뷰 작업의 실행 임대가 유효하지 않습니다.")

    return row.result_markdown


def save_review_checkpoint(
    connection: Connection,
    task: ClaimedReviewTask,
    *,
    part_index: int,
    input_fingerprint: str,
    result_markdown: str,
) -> None:
    """
    유효한 임대로 완료된 리뷰 응답을 기록
    """
    saved_task_id = connection.execute(
        text("""
            INSERT INTO github_review_checkpoints (
                task_id, part_index, input_fingerprint, result_markdown
            )
            SELECT t.task_id, :part_index, :input_fingerprint, :result_markdown
            FROM tasks AS t
            WHERE t.task_id = :task_id
                AND t.status = 'running'
                AND t.lease_token = :lease_token
                AND t.lease_expires_at > unixepoch()
            ON CONFLICT (task_id, part_index) DO UPDATE SET
                input_fingerprint = excluded.input_fingerprint,
                result_markdown = excluded.result_markdown
            RETURNING task_id
        """),
        {
            "task_id": task.task_id,
            "lease_token": task.lease_token,
            "part_index": part_index,
            "input_fingerprint": input_fingerprint,
            "result_markdown": result_markdown,
        },
    ).scalar_one_or_none()

    if saved_task_id is None:
        raise ReviewLeaseLostError("리뷰 작업의 실행 임대가 유효하지 않습니다.")


def get_task(task_id: str) -> RowMapping | None:
    """
    작업 ID로 현재 상태와 결과를 조회

    - 해당 ID의 작업이 없으면 None을 반환
    """
    with engine.connect() as connection:
        return connection.execute(
            text("""
                SELECT t.task_id, t.target_repo_id, t.status, t.priority, t.permission_mode,
                       t.result_markdown, t.error_code,
                       command.role_id AS command_role_id,
                       command.routing_mode AS command_routing_mode,
                       command.instruction AS command_instruction,
                       pending.request_id AS permission_request_id,
                       pending.tool_action AS permission_tool_action,
                       pending.resource_repo_id AS permission_resource_repo_id,
                       pending.reason AS permission_reason,
                       change.request_id AS change_request_id,
                       change.original_requirement AS change_original_requirement,
                       change.proposed_change AS change_proposed_change,
                       change.reason AS change_reason,
                       change.impact AS change_impact,
                       change.alternatives AS change_alternatives,
                       change.status AS change_status,
                       change.follow_up AS change_follow_up
                FROM tasks AS t
                LEFT JOIN task_commands AS command ON command.task_id = t.task_id
                LEFT JOIN permission_requests AS pending
                    ON t.status = 'waiting_approval'
                    AND pending.request_id = (
                        SELECT r.request_id FROM permission_requests AS r
                        WHERE r.task_id = t.task_id
                            AND r.resource_repo_id = t.target_repo_id
                            AND r.status = 'pending'
                        ORDER BY r.created_at, r.request_id
                        LIMIT 1
                    )
                LEFT JOIN change_requests AS change
                    ON change.request_id = (
                        SELECT r.request_id FROM change_requests AS r
                        WHERE r.task_id = t.task_id
                        ORDER BY (r.status = 'pending' OR (r.status = 'denied' AND r.follow_up IS NULL)) DESC,
                                 r.created_at DESC, r.rowid DESC
                        LIMIT 1
                    )
                WHERE t.task_id = :task_id
            """),
            {
                "task_id": task_id,
            },
        ).mappings().one_or_none()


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


def _list_tasks(connection: Connection, limit: int, offset: int) -> Sequence[RowMapping]:
    return connection.execute(
        text("""
            SELECT task_id, target_repo_id, status
            FROM tasks
            ORDER BY created_at DESC, task_id DESC
            LIMIT :limit OFFSET :offset
        """),
        {
            "limit": limit,
            "offset": offset,
        },
    ).mappings().all()


def list_tasks(limit: int, offset: int) -> Sequence[RowMapping]:
    """
    등록 시간이 최근인 작업부터 지정된 범위만 조회

    - 등록 시간이 같으면 작업 ID를 기준으로 순서 결정
    - offset만큼 건너뛴 뒤 최대 limit개를 반환
    """
    with engine.connect() as connection:
        return _list_tasks(connection, limit, offset)


def read_task_snapshot() -> tuple[int, int, Sequence[RowMapping]]:
    """
    보관 중인 이벤트 ID 범위와 최근 작업을 같은 읽기 트랜잭션에서 조회
    """
    with engine.connect() as connection:
        oldest_id, newest_id = connection.execute(
            text("""
                SELECT
                    COALESCE((SELECT id FROM task_status_history ORDER BY id LIMIT 1), 0),
                    COALESCE((SELECT id FROM task_status_history ORDER BY id DESC LIMIT 1), 0)
            """)
        ).one()
        return oldest_id, newest_id, _list_tasks(connection, limit=20, offset=0)


def list_task_status_events(after_id: int) -> Sequence[RowMapping]:
    """
    마지막으로 전송한 ID 이후의 상태 변경을 오래된 순서부터 조회
    """
    with engine.connect() as connection:
        return connection.execute(
            text("""
                SELECT id, task_id, previous_status, status
                FROM task_status_history
                WHERE id > :after_id
                ORDER BY id
                LIMIT 100
            """),
            {"after_id": after_id},
        ).mappings().all()


def count_active_reviews() -> tuple[int, int]:
    """
    대기 중과 실행 중인 GitHub PR 리뷰 수를 반환
    """
    with engine.connect() as connection:
        queued, running = connection.execute(
            text("""
                SELECT
                    COUNT(CASE WHEN t.status = 'queued' THEN 1 END),
                    COUNT(CASE WHEN t.status = 'running' THEN 1 END)
                FROM tasks AS t
                JOIN github_review_runs AS r ON r.task_id = t.task_id
                WHERE t.status IN ('queued', 'running')
            """)
        ).one()
        return queued, running
