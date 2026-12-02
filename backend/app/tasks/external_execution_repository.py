from dataclasses import dataclass
from typing import Literal
from uuid import uuid4

from sqlalchemy import text

from app.database import engine
from app.tasks.task_leases import TaskLeaseLostError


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
