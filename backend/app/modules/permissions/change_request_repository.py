"""요구사항 변경 제안 생성·승인/거절 결정·후속 진행 방향 선택 저장소 모듈"""

from typing import Literal
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.core.database import engine
from app.modules.permissions.permission_repository import expire_task_grants
from app.modules.tasks.task_history import record_task_status_change


ChangeDecision = Literal["approved", "denied"]
ChangeFollowUp = Literal["explore_alternatives", "pm_replan", "stop"]


def request_requirement_change(
    task_id: str,
    *,
    lease_token: str,
    original_requirement: str,
    proposed_change: str,
    reason: str,
    impact: str,
    alternatives: str | None = None,
) -> str | None:
    """요구사항 변경안 저장 및 유효 임대 작업의 승인 대기 전환"""
    proposal = {
        "original_requirement": original_requirement.strip(),
        "proposed_change": proposed_change.strip(),
        "reason": reason.strip(),
        "impact": impact.strip(),
    }
    if not all(proposal.values()):
        raise ValueError("원래 요구사항, 변경안, 사유, 영향을 모두 입력해 주세요.")

    request_id = str(uuid4())
    with engine.begin() as connection:
        # 미결정 변경안이 없는 유효 임대 작업만 중단해 중복 변경 제안 방지
        suspended_task_id = connection.execute(
            text("""
                UPDATE tasks
                SET status = 'waiting_change_approval',
                    lease_token = NULL,
                    lease_expires_at = NULL,
                    lease_model = NULL,
                    lease_seat = NULL
                WHERE task_id = :task_id
                    AND status = 'running'
                    AND lease_token = :lease_token
                    AND lease_expires_at > unixepoch()
                    AND NOT EXISTS (
                        SELECT 1 FROM change_requests AS r
                        WHERE r.task_id = tasks.task_id
                            AND (r.status = 'pending' OR (r.status = 'denied' AND r.follow_up IS NULL))
                    )
                RETURNING task_id
            """),
            {"task_id": task_id, "lease_token": lease_token},
        ).scalar_one_or_none()
        if suspended_task_id is None:
            return None

        connection.execute(
            text("""
                INSERT INTO change_requests (
                    request_id, task_id, original_requirement, proposed_change, reason, impact, alternatives
                )
                VALUES (
                    :request_id, :task_id, :original_requirement, :proposed_change, :reason, :impact, :alternatives
                )
            """),
            {
                "request_id": request_id,
                "task_id": task_id,
                **proposal,
                "alternatives": (alternatives or "").strip() or None,
            },
        )
        record_task_status_change(connection, task_id, "running", "waiting_change_approval")

    return request_id


def decide_requirement_change(task_id: str, request_id: str, *, decision: ChangeDecision) -> bool:
    """대기 중인 변경안 1회 결정 및 계획 대기(`planning`) 또는 후속 선택 대기 전환"""
    next_status = "planning" if decision == "approved" else "waiting_change_decision"
    with engine.begin() as connection:
        decided_request_id = connection.execute(
            text("""
                UPDATE change_requests
                SET status = :decision, decided_at = CURRENT_TIMESTAMP
                WHERE request_id = :request_id
                    AND task_id = :task_id
                    AND status = 'pending'
                    AND EXISTS (
                        SELECT 1 FROM tasks
                        WHERE tasks.task_id = change_requests.task_id
                            AND tasks.status = 'waiting_change_approval'
                    )
                RETURNING request_id
            """),
            {"request_id": request_id, "task_id": task_id, "decision": decision},
        ).scalar_one_or_none()
        if decided_request_id is None:
            return False

        _transition_waiting_task(connection, task_id, "waiting_change_approval", next_status)

    return True


def choose_change_follow_up(task_id: str, request_id: str, *, follow_up: ChangeFollowUp) -> bool:
    """거절된 변경안의 후속 진행 방향 1회 확정 및 중단 선택 시 임시 권한 만료"""
    next_status = "cancelled" if follow_up == "stop" else "planning"
    with engine.begin() as connection:
        updated_request_id = connection.execute(
            text("""
                UPDATE change_requests
                SET follow_up = :follow_up, follow_up_at = CURRENT_TIMESTAMP
                WHERE request_id = :request_id
                    AND task_id = :task_id
                    AND status = 'denied'
                    AND follow_up IS NULL
                    AND EXISTS (
                        SELECT 1 FROM tasks
                        WHERE tasks.task_id = change_requests.task_id
                            AND tasks.status = 'waiting_change_decision'
                    )
                RETURNING request_id
            """),
            {"request_id": request_id, "task_id": task_id, "follow_up": follow_up},
        ).scalar_one_or_none()
        if updated_request_id is None:
            return False

        _transition_waiting_task(connection, task_id, "waiting_change_decision", next_status)
        if next_status == "cancelled":
            expire_task_grants(connection, task_id)

    return True


def _transition_waiting_task(
    connection: Connection,
    task_id: str,
    previous_status: str,
    status: str,
) -> None:
    """대기 중 작업 상태를 단일 조건 UPDATE로 전이하고 상태 변경 이력 기록"""
    connection.execute(
        text("""
            UPDATE tasks
            SET status = :status
            WHERE task_id = :task_id AND status = :previous_status
            RETURNING task_id
        """),
        {"task_id": task_id, "previous_status": previous_status, "status": status},
    ).scalar_one()
    record_task_status_change(connection, task_id, previous_status, status)
