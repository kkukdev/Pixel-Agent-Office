"""GitHub PR 리뷰 작업 점유·임대 종료·만료 복구·체크포인트 저장소 모듈"""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import uuid4

from sqlalchemy import bindparam, text
from sqlalchemy.engine import Connection

from app.modules.agents.agent_settings import AgentRole
from app.modules.research.search_settings import WebSearchMode
from app.modules.scheduling.scheduler_settings import DEFAULT_MAX_CONCURRENT_TASKS
from app.workers.task_leases import (
    AVAILABLE_LEASE_SEAT,
    RUN_SLOT_AVAILABLE,
    TASK_LEASE_SECONDS,
    TaskLeaseLostError,
    finish_task_lease,
    seat_candidates,
)
from app.modules.permissions.tool_permissions import PermissionMode


REVIEW_LEASE_SECONDS = TASK_LEASE_SECONDS


@dataclass(frozen=True)
class ClaimedReviewTask:
    """실행 임대를 획득한 PR 리뷰 작업 스냅샷"""

    task_id: str
    target_repo_id: int
    pull_number: int
    lease_token: str
    permission_mode: PermissionMode
    expected_head_sha: str | None = None
    expected_installation_id: int | None = None
    web_search_mode: WebSearchMode | None = None


class ReviewLeaseLostError(TaskLeaseLostError):
    """PR 리뷰 실행 임대가 만료됐거나 다른 워커로 인계됐을 때 발생하는 예외"""


def claim_review_task(
    connection: Connection,
    task_id: str,
    *,
    max_concurrent_tasks: int = DEFAULT_MAX_CONCURRENT_TASKS,
    max_role_parallel_runs: int | None = None,
    model: str | None = None,
    max_model_parallel_runs: int | None = None,
    seat_role: AgentRole | None = None,
) -> ClaimedReviewTask | None:
    """UUID로 지정한 대기 상태 PR 리뷰 작업 1건 점유"""
    return _claim_review_task(
        connection,
        task_id,
        (),
        max_concurrent_tasks=max_concurrent_tasks,
        max_role_parallel_runs=max_role_parallel_runs,
        model=model,
        max_model_parallel_runs=max_model_parallel_runs,
        seat_role=seat_role,
    )


def claim_next_review_task(
    connection: Connection,
    allowed_repo_ids: Sequence[int],
    *,
    max_concurrent_tasks: int = DEFAULT_MAX_CONCURRENT_TASKS,
    max_role_parallel_runs: int | None = None,
    model: str | None = None,
    max_model_parallel_runs: int | None = None,
    seat_role: AgentRole | None = None,
) -> ClaimedReviewTask | None:
    """허용된 저장소의 대기 PR 리뷰를 우선순위·등록 시각 순으로 1건 점유"""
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
        seat_role=seat_role,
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
    seat_role: AgentRole | None,
) -> ClaimedReviewTask | None:
    """전역·역할·모델 한도와 빈 좌석 검증을 단일 UPDATE에서 수행하고 실행 임대 기록"""
    lease_token = str(uuid4())
    # MATERIALIZED CTE로 빈 좌석 1개를 고정해 SET 절과 WHERE 존재 검사가 동일 좌석을 참조하도록 보장
    task = connection.execute(
        text(f"""
            WITH free_seat AS MATERIALIZED ({AVAILABLE_LEASE_SEAT})
            UPDATE tasks
            SET status = 'running',
                lease_token = :lease_token,
                lease_expires_at = unixepoch() + :lease_seconds,
                lease_model = :model,
                lease_seat = (SELECT value FROM free_seat)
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
                AND ({RUN_SLOT_AVAILABLE})
                AND (:seat_candidates IS NULL OR EXISTS (SELECT 1 FROM free_seat))
                AND EXISTS (
                    SELECT 1
                    FROM github_review_runs AS r
                    WHERE r.task_id = tasks.task_id
                )
            RETURNING task_id, target_repo_id, permission_mode, web_search_mode
        """).bindparams(bindparam("allowed_repo_ids", expanding=True)),
        {
            "task_id": task_id,
            "allowed_repo_ids": allowed_repo_ids,
            "lease_token": lease_token,
            "lease_seconds": REVIEW_LEASE_SECONDS,
            "max_concurrent_tasks": max_concurrent_tasks,
            "role_id": "developer",
            "max_role_parallel_runs": max_role_parallel_runs,
            "model": model,
            "max_model_parallel_runs": max_model_parallel_runs,
            "seat_candidates": seat_candidates(seat_role),
        },
    ).mappings().one_or_none()

    if task is None:
        return None

    task_id = task["task_id"]

    review = connection.execute(
        text("""
            SELECT run.pull_number, delivery.head_sha, delivery.installation_id
            FROM github_review_runs AS run
            LEFT JOIN github_webhook_deliveries AS delivery ON delivery.task_id = run.task_id
            WHERE run.task_id = :task_id
        """),
        {"task_id": task_id},
    ).mappings().one()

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
        pull_number=review["pull_number"],
        lease_token=lease_token,
        permission_mode=task["permission_mode"],
        expected_head_sha=review["head_sha"],
        expected_installation_id=review["installation_id"],
        web_search_mode=task["web_search_mode"],
    )


def finish_review_task(
    connection: Connection,
    task_id: str,
    *,
    lease_token: str,
    result_markdown: str | None = None,
    error_code: str | None = None,
    github_review_url: str | None = None,
    review_publication_error: str | None = None,
    search_trace_json: str | None = None,
) -> bool:
    """실행 중인 PR 리뷰의 최종 결과·게시 결과·상태 이력을 단일 트랜잭션에 저장"""
    finished = finish_task_lease(
        connection,
        task_id,
        lease_token=lease_token,
        task_kind="review",
        result_markdown=result_markdown,
        error_code=error_code,
        search_trace_json=search_trace_json,
    )
    if finished:
        # 최종 완료·실패 확정 시 임시 복구용 prepared_markdown 정리
        connection.execute(text("""
            UPDATE github_review_publications
            SET github_url = :github_url, error_code = :publication_error, prepared_markdown = NULL
            WHERE task_id = :task_id
        """), {
            "task_id": task_id,
            "github_url": github_review_url,
            "publication_error": review_publication_error,
        })
    return finished


def requeue_expired_review_tasks(
    connection: Connection,
    allowed_repo_ids: Sequence[int],
    *,
    recovered_task_ids: list[str] | None = None,
) -> int:
    """임대가 만료된 PR 리뷰 작업을 대기열(`queued`)로 복구하고 복구 건수 반환"""
    if not allowed_repo_ids:
        return 0

    task_ids = connection.execute(
        text("""
            UPDATE tasks
            SET status = 'queued',
                lease_token = NULL,
                lease_expires_at = NULL,
                lease_model = NULL,
                lease_seat = NULL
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
    if recovered_task_ids is not None:
        recovered_task_ids.extend(task_ids)

    return len(task_ids)


def get_review_checkpoint(
    connection: Connection,
    task: ClaimedReviewTask,
    *,
    part_index: int,
    input_fingerprint: str,
) -> str | None:
    """유효한 임대 검증과 함께 동일 입력 해시로 저장된 부분 리뷰 체크포인트 조회

    Raises:
        ReviewLeaseLostError: 현재 작업 임대가 만료 또는 상실된 경우 발생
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
    """유효한 임대 조건 하에 완료된 부분 리뷰 응답을 체크포인트 테이블에 업서트

    Raises:
        ReviewLeaseLostError: 저장 시점에 작업 임대가 만료 또는 상실된 경우 발생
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
