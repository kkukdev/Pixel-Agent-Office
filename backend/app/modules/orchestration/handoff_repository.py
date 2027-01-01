"""자동 PM 계획의 고정 스냅샷과 성공한 시도의 산출물 인계 저장소"""

from typing import Literal
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.modules.runtimes.contracts import ExecutionId, ProfileId, RuntimeContract, RuntimeRun, RuntimeWorkspace


HANDOFF_SUMMARY_LIMIT = 12000


class PlanSnapshot(RuntimeWorkspace):
    """PM 명령 접수 시 승인된 프로젝트와 읽기 스냅샷 참조"""

    project_id: ProfileId

    @property
    def workspace(self) -> RuntimeWorkspace:
        """CLI 실행 요청의 기존 읽기 전용 참조로 변환"""
        return RuntimeWorkspace(workspace_id=self.workspace_id, snapshot_sha=self.snapshot_sha)


class StepHandoff(RuntimeContract):
    """한 선행 작업의 완료 시도와 불변 결과를 가리키는 내부 인계"""

    message_id: ExecutionId
    parent_task_id: ExecutionId
    from_task_id: ExecutionId
    to_task_id: ExecutionId
    artifact_id: ExecutionId
    run_id: ExecutionId
    attempt_id: ExecutionId
    snapshot: PlanSnapshot
    summary: str
    kind: Literal["handoff"] = "handoff"
    schema_version: Literal[1] = 1


def insert_plan_snapshot(connection: Connection, parent_task_id: str, snapshot: PlanSnapshot) -> None:
    """PM 명령 등록 트랜잭션에 인증된 프로젝트 스냅샷을 함께 고정"""
    connection.execute(text("""
        INSERT INTO pm_plan_snapshots (parent_task_id, project_id, workspace_id, snapshot_sha)
        VALUES (:task_id, :project_id, :workspace_id, :snapshot_sha)
    """), {"task_id": parent_task_id, **snapshot.model_dump()})


def read_plan_snapshot(connection: Connection, parent_task_id: str) -> PlanSnapshot | None:
    """자동 계획의 고정 스냅샷을 조회하고 기존 계획은 빈 참조로 구분"""
    row = connection.execute(text("""
        SELECT project_id, workspace_id, snapshot_sha FROM pm_plan_snapshots WHERE parent_task_id = :task_id
    """), {"task_id": parent_task_id}).mappings().one_or_none()
    return PlanSnapshot.model_validate(dict(row)) if row is not None else None


def publish_step_handoffs(connection: Connection, parent_task_id: str, run: RuntimeRun, summary: str) -> None:
    """완료 상태와 같은 트랜잭션에서 현재 시도의 산출물을 직접 후속 단계에 인계"""
    params = {"task_id": run.task_id, "parent": parent_task_id, "run_id": run.run_id, "attempt": run.attempt_id}
    artifact_id = connection.execute(text("""
        INSERT INTO pm_step_artifacts (artifact_id, task_id, run_id, event_seq, summary)
        SELECT :artifact, run.task_id, run.run_id, event.seq, :summary
        FROM runtime_runs AS run
        JOIN runtime_events AS event ON event.run_id = run.run_id AND event.seq = run.last_seq
        JOIN tasks AS source ON source.task_id = run.task_id
        JOIN tasks AS parent ON parent.task_id = source.parent_task_id AND parent.status = 'waiting_children'
        JOIN pm_plan_snapshots AS plan ON plan.parent_task_id = parent.task_id
        WHERE run.task_id = :task_id AND run.run_id = :run_id AND run.attempt_id = :attempt
            AND event.attempt_id = :attempt AND event.kind = 'completed' AND run.status = 'completed'
            AND source.parent_task_id = :parent AND source.status = 'completed'
        ON CONFLICT (task_id) DO NOTHING
        RETURNING artifact_id
    """), {**params, "artifact": str(uuid4()), "summary": summary[:HANDOFF_SUMMARY_LIMIT]}).scalar_one_or_none()
    if artifact_id is None:
        # 동일 시도의 재전달은 기존 인계를 유지하고 다른 시도나 미완료 결과는 거절
        duplicate = connection.execute(text("""
            SELECT 1 FROM pm_step_artifacts AS artifact
            JOIN runtime_events AS event ON event.run_id = artifact.run_id AND event.seq = artifact.event_seq
            JOIN tasks AS source ON source.task_id = artifact.task_id
            WHERE artifact.task_id = :task_id AND artifact.run_id = :run_id
                AND event.attempt_id = :attempt AND source.parent_task_id = :parent
        """), params).scalar()
        if not duplicate:
            raise ValueError("현재 완료 시도의 산출물만 PM 계획에 인계할 수 있습니다.")
        return

    recipients = connection.execute(text("""
        SELECT child.task_id FROM task_dependencies AS edge
        JOIN tasks AS child ON child.task_id = edge.task_id
        WHERE edge.prerequisite_task_id = :task_id AND child.parent_task_id = :parent
            AND child.status = 'waiting_dependencies'
    """), params).scalars().all()
    if recipients:
        connection.execute(text("""
            INSERT INTO pm_task_handoffs (message_id, parent_task_id, from_task_id, to_task_id)
            VALUES (:message_id, :parent, :task_id, :recipient)
        """), [{**params, "message_id": str(uuid4()), "recipient": recipient} for recipient in recipients])


def read_step_handoffs(connection: Connection, parent_task_id: str, task_id: str) -> tuple[StepHandoff, ...]:
    """같은 계획의 직접 선행 단계가 전달한 완료 시도와 결과를 등록 순서로 조회"""
    snapshot = read_plan_snapshot(connection, parent_task_id)
    if snapshot is None:
        return ()
    rows = connection.execute(text("""
        SELECT handoff.message_id, handoff.parent_task_id, handoff.from_task_id, handoff.to_task_id,
               artifact.artifact_id, artifact.run_id,
               event.attempt_id, artifact.summary
        FROM pm_task_handoffs AS handoff
        JOIN pm_step_artifacts AS artifact ON artifact.task_id = handoff.from_task_id
        JOIN runtime_events AS event ON event.run_id = artifact.run_id AND event.seq = artifact.event_seq
        JOIN tasks AS source ON source.task_id = handoff.from_task_id AND source.parent_task_id = handoff.parent_task_id
        JOIN tasks AS child ON child.task_id = handoff.to_task_id AND child.parent_task_id = handoff.parent_task_id
        WHERE handoff.parent_task_id = :parent AND handoff.to_task_id = :task_id AND event.kind = 'completed'
        ORDER BY source.rowid
    """), {"parent": parent_task_id, "task_id": task_id}).mappings()
    return tuple(StepHandoff(snapshot=snapshot, **row) for row in rows)


def attach_completed_dependency(connection: Connection, parent_task_id: str, task_id: str, source_id: str) -> str:
    """새 검토·재작업 노드에 같은 계획의 기존 완료 산출물만 간선으로 추가"""
    params = {"parent": parent_task_id, "task_id": task_id, "source": source_id}
    artifact = connection.execute(text("""
        SELECT artifact.artifact_id FROM pm_step_artifacts AS artifact
        JOIN tasks AS source ON source.task_id = artifact.task_id AND source.status = 'completed'
        JOIN tasks AS child ON child.parent_task_id = source.parent_task_id AND child.status = 'waiting_dependencies'
        WHERE source.task_id = :source AND source.parent_task_id = :parent AND child.task_id = :task_id
            AND source.rowid < child.rowid
    """), params).scalar_one_or_none()
    if artifact is None:
        raise ValueError("같은 계획의 앞선 완료 산출물만 후속 작업에 인계할 수 있습니다.")
    # 새 노드에서 이미 완료된 노드로만 이어지는 간선이므로 순환 없이 기존 인계를 재사용
    connection.execute(text("""
        INSERT INTO task_dependencies (task_id, prerequisite_task_id) VALUES (:task_id, :source)
    """), params)
    connection.execute(text("""
        INSERT INTO pm_task_handoffs (message_id, parent_task_id, from_task_id, to_task_id)
        VALUES (:message, :parent, :source, :task_id)
    """), {**params, "message": str(uuid4())})
    return artifact
