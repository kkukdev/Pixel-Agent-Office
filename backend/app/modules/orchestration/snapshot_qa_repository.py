"""PM 스냅샷 검토 자료·승인·재작업 상태의 저장과 완료 게이트"""

from typing import Literal

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.modules.runtimes.contracts import ExecutionId, RuntimeContract, SnapshotSha
from app.modules.runtimes.qa_contracts import PreparedQaEvidence, SnapshotQaResult


MAX_PM_REWORKS = 2
QaPhase = Literal[
    "waiting_source", "waiting_evidence", "reviewing", "rework_requested", "awaiting_approval",
    "approved", "rejected", "exhausted", "failed",
]


class SnapshotQaStatus(RuntimeContract):
    """작업 상세에 노출할 현재 검토 단계와 검증된 판정"""

    status: QaPhase
    snapshot_sha: SnapshotSha
    source_task_id: ExecutionId | None
    review_task_id: ExecutionId | None
    rework_count: int
    max_reworks: Literal[2] = MAX_PM_REWORKS
    result: SnapshotQaResult | None


def enroll_snapshot_qa(connection: Connection, parent_task_id: str) -> None:
    """스냅샷 고정과 같은 트랜잭션에서 명시적인 QA 요청 등록"""
    connection.execute(text("""
        INSERT INTO pm_snapshot_qa (parent_task_id, status) VALUES (:task_id, 'waiting_source')
    """), {"task_id": parent_task_id})


def read_snapshot_qa(connection: Connection, parent_task_id: str) -> SnapshotQaStatus | None:
    """현재 상태와 판정만 조회하고 승인된 diff·테스트 원문은 제외"""
    row = connection.execute(text("""
        SELECT qa.status, qa.source_task_id, qa.review_task_id, qa.rework_count, plan.snapshot_sha, review.result_json
        FROM pm_snapshot_qa AS qa JOIN pm_plan_snapshots AS plan USING (parent_task_id)
        LEFT JOIN pm_snapshot_reviews AS review ON review.review_task_id = qa.review_task_id
        WHERE qa.parent_task_id = :task_id
    """), {"task_id": parent_task_id}).mappings().one_or_none()
    if row is None:
        return None
    fields = dict(row)
    raw = fields.pop("result_json")
    return SnapshotQaStatus(**fields, result=SnapshotQaResult.model_validate_json(raw) if raw is not None else None)


def set_qa_source(connection: Connection, parent_task_id: str, source_task_id: str) -> None:
    """계획 부착 또는 승인된 재작업에서 다음 검토의 산출물 생산자 확정"""
    connection.execute(text("""
        UPDATE pm_snapshot_qa SET source_task_id = :source WHERE parent_task_id = :task_id AND status = 'waiting_source'
    """), {"task_id": parent_task_id, "source": source_task_id})


def lock_qa_decision(connection: Connection, parent_task_id: str, reference_id: str, *, evidence: bool) -> bool:
    """현재 자료 또는 검토 ID에 대한 요청만 쓰기 잠금으로 확보해 중복 확장 방지"""
    row = connection.execute(text("""
        UPDATE pm_snapshot_qa SET status = status
        WHERE parent_task_id = :parent AND EXISTS (
            SELECT 1 FROM tasks WHERE task_id = :parent AND status = 'waiting_children'
        ) AND (
            (:evidence AND status = 'waiting_evidence' AND source_task_id = :reference)
            OR (NOT :evidence AND status IN ('awaiting_approval', 'rework_requested') AND review_task_id = :reference)
        )
        RETURNING parent_task_id
    """), {"parent": parent_task_id, "reference": reference_id, "evidence": evidence}).scalar_one_or_none()
    return row is not None


def insert_snapshot_review(
    connection: Connection, parent_task_id: str, review_task_id: str, artifact_id: str, evidence: PreparedQaEvidence,
) -> None:
    """승인된 정규화 자료를 산출물 한 건 및 검토 작업과 연결"""
    connection.execute(text("""
        INSERT INTO pm_snapshot_reviews (review_task_id, parent_task_id, source_artifact_id, evidence_json)
        VALUES (:review, :parent, :artifact, :evidence)
    """), {"parent": parent_task_id, "review": review_task_id, "artifact": artifact_id, "evidence": evidence.model_dump_json()})
    connection.execute(text("""
        UPDATE pm_snapshot_qa SET review_task_id = :review, status = 'reviewing' WHERE parent_task_id = :parent
    """), {"parent": parent_task_id, "review": review_task_id})


def read_review_evidence(connection: Connection, task_id: str) -> PreparedQaEvidence | None:
    """전용 QA 노드가 승인받아 저장한 공급자 전송 자료 조회"""
    raw = connection.execute(text("""
        SELECT evidence_json FROM pm_snapshot_reviews WHERE review_task_id = :task_id
    """), {"task_id": task_id}).scalar_one_or_none()
    return PreparedQaEvidence.model_validate_json(raw) if raw is not None else None


def store_review_result(connection: Connection, task_id: str, result: SnapshotQaResult) -> None:
    """현재 검토의 스냅샷과 일치하는 판정을 활성 시도 완료 트랜잭션에서 1회 기록"""
    saved = connection.execute(text("""
        UPDATE pm_snapshot_reviews SET result_json = :result WHERE review_task_id = :task_id AND result_json IS NULL
        AND EXISTS (
            SELECT 1 FROM pm_snapshot_qa AS qa JOIN pm_plan_snapshots AS plan USING (parent_task_id)
            WHERE qa.parent_task_id = pm_snapshot_reviews.parent_task_id AND qa.review_task_id = :task_id
                AND qa.status = 'reviewing' AND plan.snapshot_sha = :snapshot
        ) RETURNING review_task_id
    """), {"task_id": task_id, "result": result.model_dump_json(), "snapshot": result.snapshot_sha}).scalar_one_or_none()
    if saved is None:
        raise ValueError("현재 스냅샷 검토의 판정만 저장할 수 있습니다.")


def record_review_decision(connection: Connection, review_task_id: str, decision: Literal["approve", "reject"]) -> None:
    """재작업으로 현재 검토가 바뀌어도 이전 승인·거절 결정 보존"""
    recorded = connection.execute(text("""
        UPDATE pm_snapshot_reviews SET decision = :decision, decided_at = unixepoch()
        WHERE review_task_id = :review AND result_json IS NOT NULL AND decision IS NULL
        RETURNING review_task_id
    """), {"review": review_task_id, "decision": decision}).scalar_one_or_none()
    if recorded is None:
        raise ValueError("결정 대기 중인 검토의 승인 또는 거절만 저장할 수 있습니다.")


def set_qa_phase(connection: Connection, parent_task_id: str, phase: QaPhase) -> None:
    """기존 스냅샷 QA 행의 단계 전환"""
    connection.execute(text("""
        UPDATE pm_snapshot_qa SET status = :status WHERE parent_task_id = :parent
    """), {"parent": parent_task_id, "status": phase})


def begin_qa_rework(connection: Connection, parent_task_id: str, source_task_id: str) -> None:
    """확보된 재작업 승인을 한 번 소비하고 다음 검토의 산출물 생산자 변경"""
    reserved = connection.execute(text("""
        UPDATE pm_snapshot_qa SET status = 'waiting_source', source_task_id = :source,
            review_task_id = NULL, rework_count = rework_count + 1
        WHERE parent_task_id = :parent AND status = 'rework_requested' AND rework_count < :limit
        RETURNING parent_task_id
    """), {"source": source_task_id, "parent": parent_task_id, "limit": MAX_PM_REWORKS}).scalar_one_or_none()
    if reserved is None:
        raise ValueError("승인된 재작업 횟수를 초과했습니다.")


def gate_pm_completion(connection: Connection, parent_task_id: str, *, successful: bool) -> tuple[bool, str | None]:
    """모든 단계 종료 뒤 검토·사용자 승인을 기다리거나 부모 종료 사유 반환"""
    qa = read_snapshot_qa(connection, parent_task_id)
    if qa is None:
        return True, None
    if not successful:
        set_qa_phase(connection, parent_task_id, "failed")
        return True, "pm_step_failed"

    phase = qa.status
    if phase == "waiting_source":
        phase = "waiting_evidence"
        set_qa_phase(connection, parent_task_id, phase)
    elif phase == "reviewing":
        verdict = qa.result.verdict if qa.result else None
        if verdict == "pass":
            phase = "awaiting_approval"
        elif verdict == "fail":
            phase = "rework_requested" if qa.rework_count < MAX_PM_REWORKS else "exhausted"
        else:
            phase = "failed"
        set_qa_phase(connection, parent_task_id, phase)

    errors = {"rejected": "qa_rejected", "exhausted": "qa_rework_limit", "failed": "qa_insufficient_evidence"}
    return phase == "approved" or phase in errors, errors.get(phase)
