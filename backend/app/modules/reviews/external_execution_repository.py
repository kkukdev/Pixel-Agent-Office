"""외부 부수 효과(GitHub 리뷰 게시 등)의 멱등 예약·취소·확정 저장소 모듈"""

from dataclasses import dataclass
from typing import Literal
from uuid import uuid4

from sqlalchemy import text

from app.core.database import engine
from app.workers.task_leases import TaskLeaseLostError


# GitHub POST 요청 전송 전에 중단된 것이 확정적인 사전 검사 오류 코드
_PRE_SUBMIT_ABORT_CODES = (
    "github_publish_visibility",
    "github_publish_permission_denied",
    "github_publish_pr_changed",
)


@dataclass(frozen=True)
class ExternalExecution:
    """외부 실행 예약 레코드 상태 스냅샷"""

    execution_id: str
    state: Literal["reserved", "needs_check", "completed"]
    external_id: str | None = None


def reserve_external_execution(
    task_id: str,
    *,
    target_repo_id: int,
    lease_token: str,
    action: str,
    operation_key: str,
) -> ExternalExecution:
    """저장소·행동·작업 키 단위 최초 예약 1건만 신규 외부 요청 허용

    `operation_key`는 재시도 간 동일하게 산출되는 결정적 키 사용
    최초 예약은 반환 전 DB에 커밋하며, 결과가 비어 있는 기존 예약은 `needs_check`로 반환해
    외부에서 `execution_id` 기반 실제 게시 여부를 먼저 조회하도록 유도
    """
    params = {
        "execution_id": str(uuid4()),
        "task_id": task_id,
        "target_repo_id": target_repo_id,
        "lease_token": lease_token,
        "action": action,
        "operation_key": operation_key,
    }
    with engine.begin() as connection:
        # UNIQUE(target_repo_id, action, operation_key) 충돌 시 INSERT 무시로 단일 예약 보장
        reserved_id = connection.execute(text("""
            INSERT INTO external_executions
                (execution_id, task_id, target_repo_id, action, operation_key)
            SELECT :execution_id, task_id, target_repo_id, :action, :operation_key
            FROM tasks
            WHERE task_id = :task_id AND target_repo_id = :target_repo_id
                AND status = 'running' AND lease_token = :lease_token AND lease_expires_at > unixepoch()
            ON CONFLICT (target_repo_id, action, operation_key) DO NOTHING
            RETURNING execution_id
        """), params).scalar_one_or_none()
        if reserved_id is not None:
            return ExternalExecution(reserved_id, "reserved")

        existing = connection.execute(text("""
            SELECT execution.execution_id, execution.external_id
            FROM external_executions AS execution
            JOIN tasks AS requested_task ON requested_task.task_id = :task_id
                AND requested_task.target_repo_id = execution.target_repo_id
                AND requested_task.status = 'running' AND requested_task.lease_token = :lease_token
                AND requested_task.lease_expires_at > unixepoch()
            WHERE execution.target_repo_id = :target_repo_id
                AND execution.action = :action AND execution.operation_key = :operation_key
        """), params).mappings().one_or_none()
        if existing is None:
            raise TaskLeaseLostError("지정한 저장소에서 외부 실행을 예약할 수 있는 작업 임대가 없습니다.")
        if existing["external_id"] is None:
            return ExternalExecution(existing["execution_id"], "needs_check")
        return ExternalExecution(existing["execution_id"], "completed", existing["external_id"])


def reserve_manual_external_execution(
    task_id: str,
    *,
    target_repo_id: int,
    action: str,
    operation_key: str,
) -> ExternalExecution | None:
    """완료된 리뷰 작업의 관리자 수동 게시 요청 멱등 예약

    이전 자동 게시가 POST 전송 전 사전 검사 오류로 중단된 미확정 예약은 새 ID로 교체해 재요청 허용
    전송 이후 상태가 불확실한 예약은 `needs_check`로 반환해 기존 게시 여부 우선 확인 유도
    """
    with engine.begin() as connection:
        task_row = connection.execute(text("""
            SELECT t.task_id, pub.error_code AS publication_error
            FROM tasks AS t
            LEFT JOIN github_review_publications AS pub ON pub.task_id = t.task_id
            WHERE t.task_id = :task_id
                AND t.target_repo_id = :target_repo_id
                AND t.status = 'completed'
                AND t.result_markdown IS NOT NULL
        """), {"task_id": task_id, "target_repo_id": target_repo_id}).mappings().one_or_none()
        if task_row is None:
            return None

        params = {
            "execution_id": str(uuid4()),
            "task_id": task_id,
            "target_repo_id": target_repo_id,
            "action": action,
            "operation_key": operation_key,
        }
        reserved_id = connection.execute(text("""
            INSERT INTO external_executions
                (execution_id, task_id, target_repo_id, action, operation_key)
            VALUES (:execution_id, :task_id, :target_repo_id, :action, :operation_key)
            ON CONFLICT (target_repo_id, action, operation_key) DO NOTHING
            RETURNING execution_id
        """), params).scalar_one_or_none()
        if reserved_id is not None:
            return ExternalExecution(reserved_id, "reserved")

        existing = connection.execute(text("""
            SELECT execution_id, external_id
            FROM external_executions
            WHERE target_repo_id = :target_repo_id
                AND action = :action
                AND operation_key = :operation_key
        """), params).mappings().one_or_none()
        if existing is None:
            return None
        if existing["external_id"] is not None:
            return ExternalExecution(existing["execution_id"], "completed", existing["external_id"])

        # POST 전송 전에 중단된 것이 확정적인 기존 예약은 새 execution_id로 대체
        if task_row["publication_error"] in _PRE_SUBMIT_ABORT_CODES:
            new_execution_id = str(uuid4())
            updated_id = connection.execute(text("""
                UPDATE external_executions
                SET execution_id = :new_execution_id, reserved_at = unixepoch()
                WHERE execution_id = :old_execution_id
                    AND target_repo_id = :target_repo_id
                    AND external_id IS NULL
                RETURNING execution_id
            """), {
                "new_execution_id": new_execution_id,
                "old_execution_id": existing["execution_id"],
                "target_repo_id": target_repo_id,
            }).scalar_one_or_none()
            if updated_id is not None:
                return ExternalExecution(updated_id, "reserved")

        return ExternalExecution(existing["execution_id"], "needs_check")


def discard_unsubmitted_external_execution(execution_id: str, *, target_repo_id: int) -> bool:
    """외부 POST 전송 전 사전 검사에서 중단된 미확정 예약 행 삭제"""
    with engine.begin() as connection:
        deleted_id = connection.execute(text("""
            DELETE FROM external_executions
            WHERE execution_id = :execution_id
                AND target_repo_id = :target_repo_id
                AND external_id IS NULL
            RETURNING execution_id
        """), {"execution_id": execution_id, "target_repo_id": target_repo_id}).scalar_one_or_none()
        return deleted_id is not None


def confirm_external_execution(execution_id: str, *, target_repo_id: int, external_id: str) -> bool:
    """외부 응답 또는 조회로 확인한 결과 ID 확정 저장(확정 이후 동일 ID만 멱등 허용)"""
    if not external_id.strip():
        raise ValueError("확인한 외부 결과 ID를 입력해 주세요.")

    with engine.begin() as connection:
        confirmed_id = connection.execute(text("""
            UPDATE external_executions
            SET external_id = :external_id, confirmed_at = COALESCE(confirmed_at, unixepoch())
            WHERE execution_id = :execution_id AND target_repo_id = :target_repo_id
                AND (external_id IS NULL OR external_id = :external_id)
            RETURNING execution_id
        """), {
            "execution_id": execution_id,
            "target_repo_id": target_repo_id,
            "external_id": external_id,
        }).scalar_one_or_none()
        return confirmed_id is not None
