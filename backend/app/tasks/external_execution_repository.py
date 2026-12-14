from dataclasses import dataclass
from typing import Literal
from uuid import uuid4

from sqlalchemy import text

from app.database import engine
from app.tasks.task_leases import TaskLeaseLostError


# GitHub POST 요청 전송 전에 중단된 것이 확정적인 사전 검사 오류 코드
_PRE_SUBMIT_ABORT_CODES = (
    "github_publish_visibility",
    "github_publish_permission_denied",
    "github_publish_pr_changed",
)


@dataclass(frozen=True)
class ExternalExecution:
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
    """같은 저장소·행동·키에서 최초 예약 한 건만 새 외부 요청을 보낼 수 있다.

    operation_key는 재시도 간 동일하게 계산할 수 있어야 한다. 최초 예약은 호출자에게
    반환하기 전에 DB에 커밋한다. 결과가 비어 있는 기존 예약은 외부에서 execution_id로
    실제 결과를 찾아야 한다. 조회에서 결과가 보이지 않아도 기존 요청의 미실행은 확정할 수 없다.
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
    """완료된 리뷰 작업의 관리자 수동 게시 요청을 멱등하게 예약한다.

    이전 자동 게시에 POST 전송 전(visibility/permission/head 변경) 중단으로 남은
    미확정 예약이 있으면 이를 교체해 새 요청을 허용하고, 전송 이후 상태가 불확실한
    예약은 needs_check로 돌려 기존 게시 여부를 먼저 확인하게 한다.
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

        # POST 전송 전에 중단된 것이 확정적인 기존 예약은 새 execution_id로 대체한다.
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
    """외부 POST 요청을 보내기 전 사전 검사에서 중단된 미확정 예약을 정리한다."""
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
    """외부 응답이나 조회로 확인한 ID를 저장한다. 이후에는 같은 ID만 다시 확인할 수 있다."""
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
