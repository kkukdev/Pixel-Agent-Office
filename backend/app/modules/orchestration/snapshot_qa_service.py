"""승인된 스냅샷 QA 접수와 사용자 결정에 따른 DAG 확장"""

from collections.abc import Mapping
from typing import Literal

from pydantic import field_validator
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.core import database
from app.modules.agents.agent_settings import load_agent_settings
from app.modules.orchestration.handoff_repository import PlanSnapshot, attach_completed_dependency, read_plan_snapshot
from app.modules.orchestration.plan_repository import advance_task_plan
from app.modules.orchestration.snapshot_qa_repository import (
    SnapshotQaStatus, begin_qa_rework, insert_snapshot_review, lock_qa_decision, read_snapshot_qa,
    record_review_decision, set_qa_phase,
)
from app.modules.permissions.tool_permissions import PermissionMode
from app.modules.projects.repository_settings import AllowedRepository
from app.modules.runtimes.contracts import ExecutionId, RuntimeSelection
from app.modules.runtimes.gemini_qa import prepare_qa_evidence
from app.modules.runtimes.qa_contracts import ApprovedQaSnapshot, QaContract
from app.modules.runtimes.runtime_profiles import (
    RuntimeProfileError, load_runtime_profiles, pin_runtime_choice, require_project_snapshot,
)
from app.modules.tasks.task_repository import insert_command_task
from app.modules.workspaces.workspace_store import WorkspaceOwner, read_workspace_snapshot


class SnapshotQaSubmission(QaContract):
    """자료 출처와 Gemini 전송을 확인한 현재 산출물의 QA 등록"""

    source_task_id: ExecutionId
    confirm_send: Literal[True]
    evidence: ApprovedQaSnapshot

    @field_validator("confirm_send", mode="before")
    @classmethod
    def require_explicit_confirmation(cls, value: object) -> bool:
        """JSON의 명시적 true만 공급자 전송 승인으로 수용"""
        if value is not True:
            raise ValueError("QA 자료 전송 확인이 필요합니다.")
        return True


class SnapshotQaDecision(QaContract):
    """현재 검토에 대한 최종 채택 또는 재작업 승인·거절"""

    review_task_id: ExecutionId
    decision: Literal["approve", "reject"]


class QaWorkflowConflict(ValueError):
    """요청의 산출물 또는 검토가 현재 결정 단계와 다른 경우"""


def _authorized_plan(
    connection: Connection, parent: str, repositories: Mapping[str, AllowedRepository],
) -> tuple[PlanSnapshot, int, PermissionMode]:
    """사용자 세션이 현재 고정 프로젝트와 같은 저장소에 접근 가능한지 확인"""
    snapshot = read_plan_snapshot(connection, parent)
    row = connection.execute(text("""
        SELECT target_repo_id, permission_mode FROM tasks WHERE task_id = :parent
    """), {"parent": parent}).one_or_none()
    repository = repositories.get(snapshot.project_id) if snapshot is not None else None
    if snapshot is None or row is None or repository is None or repository.repo_id != row.target_repo_id:
        raise LookupError("접근 가능한 스냅샷 QA 계획을 찾을 수 없습니다.")
    if repository.workspace_checkout:
        try:
            if require_project_snapshot(load_runtime_profiles(), snapshot.project_id) != snapshot.workspace:
                raise RuntimeProfileError("고정 스냅샷의 승인을 확인해 주세요.")
            read_workspace_snapshot(WorkspaceOwner(
                project_id=repository.project_id, task_id=parent, repo_id=repository.repo_id,
                installation_id=repository.installation_id, workspace_id=snapshot.workspace_id, base_sha=snapshot.snapshot_sha,
            ))
        except (OSError, ValueError):
            raise QaWorkflowConflict("계획에 고정된 봉인 스냅샷을 먼저 확인해 주세요.") from None
    return snapshot, repository.repo_id, row.permission_mode


def _insert_text_step(
    connection: Connection, parent: str, snapshot: PlanSnapshot, *, repo_id: int, permission_mode: PermissionMode,
    role_id: str, instruction: str,
) -> str:
    """현재도 허용된 스냅샷의 새 단계만 기존 API 텍스트 규칙으로 등록"""
    settings = load_runtime_profiles()
    if require_project_snapshot(settings, snapshot.project_id) != snapshot.workspace:
        raise RuntimeProfileError("계획에 고정된 프로젝트 스냅샷 설정을 확인해 주세요.")
    if not any(role.role_id == role_id and role.max_parallel_runs > 0 for role in load_agent_settings().roles):
        raise RuntimeProfileError("새 검토 또는 재작업의 실행 역할을 설정해 주세요.")
    choice = pin_runtime_choice(
        role_id, project_id=snapshot.project_id, capability="text", selection=RuntimeSelection(mode="automatic"), settings=settings,
    )
    return insert_command_task(
        connection, role_id=role_id, routing_mode="direct", instruction=instruction, target_repo_id=repo_id,
        permission_mode=permission_mode, web_search_mode="off", parent_task_id=parent,
        status="waiting_dependencies", runtime_choice=choice,
    )


def submit_snapshot_review(
    parent: str, request: SnapshotQaSubmission, *, repositories: Mapping[str, AllowedRepository],
) -> SnapshotQaStatus:
    """자료 승인마다 같은 산출물을 검토하는 노드를 한 번 등록"""
    evidence = prepare_qa_evidence(request.evidence)
    with database.engine.begin() as connection:
        locked = lock_qa_decision(connection, parent, request.source_task_id, evidence=True)
        snapshot, repo_id, permission_mode = _authorized_plan(connection, parent, repositories)
        if not locked:
            raise QaWorkflowConflict("현재 검토할 산출물을 새로고침해 주세요.")
        if evidence.snapshot_sha != snapshot.snapshot_sha:
            raise RuntimeProfileError("검토 자료는 계획에 고정된 스냅샷과 일치해야 합니다.")

        review = _insert_text_step(
            connection, parent, snapshot, repo_id=repo_id, permission_mode=permission_mode,
            role_id="qa", instruction="승인된 스냅샷 변경 내용과 테스트 집계 검토",
        )
        artifact = attach_completed_dependency(connection, parent, review, request.source_task_id)
        insert_snapshot_review(connection, parent, review, artifact, evidence)
        advance_task_plan(connection, parent)
        status = read_snapshot_qa(connection, parent)
        assert status is not None
        return status


def decide_snapshot_review(
    parent: str, request: SnapshotQaDecision, *, repositories: Mapping[str, AllowedRepository],
) -> SnapshotQaStatus:
    """거절 또는 채택을 확정하고 승인된 재작업에만 새 단계를 한 번 생성"""
    with database.engine.begin() as connection:
        locked = lock_qa_decision(connection, parent, request.review_task_id, evidence=False)
        snapshot, repo_id, permission_mode = _authorized_plan(connection, parent, repositories)
        current = read_snapshot_qa(connection, parent)
        if not locked or current is None or current.source_task_id is None:
            raise QaWorkflowConflict("현재 결정할 검토를 새로고침해 주세요.")

        record_review_decision(connection, request.review_task_id, request.decision)
        if request.decision == "reject":
            set_qa_phase(connection, parent, "rejected")
        elif current.status == "awaiting_approval":
            set_qa_phase(connection, parent, "approved")
        else:
            source_role = connection.execute(text("""
                SELECT role_id FROM task_commands WHERE task_id = :task_id
            """), {"task_id": current.source_task_id}).scalar_one()
            rework = _insert_text_step(
                connection, parent, snapshot, repo_id=repo_id, permission_mode=permission_mode, role_id=source_role,
                instruction="선행 결과와 QA 지적을 검토해 같은 스냅샷에 대한 수정 제안을 작성하세요. 파일은 변경하지 마세요.",
            )
            for source in (current.source_task_id, request.review_task_id):
                attach_completed_dependency(connection, parent, rework, source)
            begin_qa_rework(connection, parent, rework)

        advance_task_plan(connection, parent)
        status = read_snapshot_qa(connection, parent)
        assert status is not None
        return status
