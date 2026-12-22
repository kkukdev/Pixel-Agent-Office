"""리뷰 작업의 임시 도구 권한 요청·승인/거절 결정·권한 만료 저장소 모듈"""

from typing import Literal
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.core.database import engine
from app.modules.tasks.task_history import record_task_status_change
from app.modules.permissions.tool_permissions import require_review_tool_permission


def request_review_permission(
    task_id: str,
    *,
    lease_token: str,
    tool_action: str,
    resource_repo_id: int,
    reason: str,
) -> str | None:
    """점유한 리뷰 작업을 승인 대기로 전환하고 실행 슬롯 반환 및 권한 요청 생성"""
    reason = reason.strip()
    if not reason:
        raise ValueError("권한 요청 사유를 입력해 주세요.")

    with engine.begin() as connection:
        task = connection.execute(
            text("""
                UPDATE tasks
                SET status = 'waiting_approval',
                    lease_token = NULL,
                    lease_expires_at = NULL,
                    lease_model = NULL,
                    lease_seat = NULL
                WHERE task_id = :task_id
                    AND target_repo_id = :resource_repo_id
                    AND status = 'running'
                    AND lease_token = :lease_token
                    AND lease_expires_at > unixepoch()
                    AND EXISTS (
                        SELECT 1 FROM github_review_runs AS review
                        WHERE review.task_id = tasks.task_id
                    )
                RETURNING target_repo_id, permission_mode
            """),
            {"task_id": task_id, "lease_token": lease_token, "resource_repo_id": resource_repo_id},
        ).mappings().one_or_none()
        if task is None:
            return None

        # 등록된 행동과 작업 저장소 범위만 요청 허용(검증 실패 시 보류 전환 포함 롤백)
        require_review_tool_permission(
            tool_action,
            permission_mode=task["permission_mode"],
            target_repo_id=task["target_repo_id"],
            requested_repo_id=resource_repo_id,
        )

        request_id = str(uuid4())
        connection.execute(
            text("""
                INSERT INTO permission_requests (request_id, task_id, tool_action, resource_repo_id, reason)
                VALUES (:request_id, :task_id, :tool_action, :resource_repo_id, :reason)
            """),
            {
                "request_id": request_id,
                "task_id": task_id,
                "tool_action": tool_action,
                "resource_repo_id": resource_repo_id,
                "reason": reason,
            },
        )
        record_task_status_change(connection, task_id, "running", "waiting_approval")

    return request_id


def decide_review_permission(
    task_id: str,
    request_id: str,
    *,
    decision: Literal["approved", "denied"],
) -> bool:
    """대기 중인 권한 요청을 1회만 승인 또는 거절하고 작업 상태 동시 전이"""
    approved = decision == "approved"
    next_status = "queued" if approved else "blocked"

    with engine.begin() as connection:
        # status = 'pending' 및 waiting_approval 조건으로 중복 결정 경합 차단
        decided_request_id = connection.execute(
            text("""
                UPDATE permission_requests
                SET status = :decision, decided_at = CURRENT_TIMESTAMP
                WHERE request_id = :request_id
                    AND task_id = :task_id
                    AND status = 'pending'
                    AND EXISTS (
                        SELECT 1 FROM tasks
                        WHERE tasks.task_id = permission_requests.task_id
                            AND tasks.target_repo_id = permission_requests.resource_repo_id
                            AND tasks.status = 'waiting_approval'
                    )
                RETURNING request_id
            """),
            {"request_id": request_id, "task_id": task_id, "decision": decision},
        ).scalar_one_or_none()
        if decided_request_id is None:
            return False

        if approved:
            connection.execute(
                text("INSERT INTO task_grants (request_id) VALUES (:request_id)"),
                {"request_id": decided_request_id},
            )
        else:
            expire_task_grants(connection, task_id)

        connection.execute(
            text("""
                UPDATE tasks
                SET status = :status, error_code = :error_code
                WHERE task_id = :task_id
            """),
            {
                "task_id": task_id,
                "status": next_status,
                "error_code": None if approved else "permission_denied",
            },
        )
        record_task_status_change(connection, task_id, "waiting_approval", next_status)

    return True


def expire_task_grants(connection: Connection, task_id: str) -> None:
    """작업 종료·취소 트랜잭션에서 해당 작업의 유효한 임시 권한 일괄 만료"""
    connection.execute(
        text("""
            UPDATE task_grants
            SET expires_at = CURRENT_TIMESTAMP
            WHERE request_id IN (
                SELECT request_id FROM permission_requests WHERE task_id = :task_id
            )
                AND (expires_at IS NULL OR expires_at > CURRENT_TIMESTAMP)
        """),
        {"task_id": task_id},
    )
