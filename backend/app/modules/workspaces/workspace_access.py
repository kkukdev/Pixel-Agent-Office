"""인증된 저장소의 checkout 허용과 작업에 고정한 Workspace 소유권 검증"""

from collections.abc import Mapping
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text

from app.core import database
from app.modules.projects.repository_settings import AllowedRepository
from app.modules.runtimes.contracts import RuntimeCommandChoice, RuntimeWorkspace
from app.modules.runtimes.runtime_profiles import RuntimeProfileSettings, load_runtime_profiles, require_project_snapshot
from app.modules.workspaces.workspace_store import WorkspaceConflict, WorkspaceOwner


def resolve_owner(
    repository: AllowedRepository, task_id: UUID, settings: RuntimeProfileSettings | None = None, *, allow_history: bool = False,
) -> WorkspaceOwner:
    """작업이 접수할 때 고정한 프로젝트·저장소·스냅샷과 현행 승인 설정 대조"""
    with database.engine.connect() as connection:
        row = connection.execute(text("""
            SELECT task.target_repo_id, choice.choice_json, plan.project_id, plan.workspace_id, plan.snapshot_sha
            FROM tasks AS task
            LEFT JOIN task_runtime_choices AS choice ON choice.task_id = task.task_id
            LEFT JOIN pm_plan_snapshots AS plan ON plan.parent_task_id = task.task_id
            WHERE task.task_id = :task_id
        """), {"task_id": str(task_id)}).one_or_none()
    if row is None or row.target_repo_id != repository.repo_id:
        raise HTTPException(status_code=404, detail="접근 가능한 작업공간 대상을 찾을 수 없습니다.")
    if row.project_id is not None:
        pinned_project = row.project_id
        pinned = RuntimeWorkspace(workspace_id=row.workspace_id, snapshot_sha=row.snapshot_sha)
    elif row.choice_json is not None:
        choice = RuntimeCommandChoice.model_validate_json(row.choice_json)
        pinned_project, pinned = choice.project_id, choice.workspace
    else:
        raise WorkspaceConflict("접수 시 읽기 스냅샷을 고정한 작업이 필요합니다.")
    if pinned_project != repository.project_id or pinned is None:
        raise WorkspaceConflict("요청한 프로젝트·작업에 고정된 스냅샷이 없습니다.")
    settings = settings if settings is not None else load_runtime_profiles()
    approved = require_project_snapshot(settings, repository.project_id)
    historical = (
        allow_history and pinned.workspace_id == approved.workspace_id
        and pinned.snapshot_sha in settings.projects[repository.project_id].workspace_read_history
    )
    if len(pinned.snapshot_sha) != 40 or (pinned != approved and not historical):
        raise WorkspaceConflict("현재 승인된 40자리 커밋 SHA와 작업의 고정 스냅샷을 확인해 주세요.")
    return WorkspaceOwner(
        project_id=repository.project_id, task_id=str(task_id), repo_id=repository.repo_id,
        installation_id=repository.installation_id, workspace_id=pinned.workspace_id, base_sha=pinned.snapshot_sha,
    )


def approved_repository(project_id: str, repositories: Mapping[str, AllowedRepository]) -> AllowedRepository:
    """관리 세션의 설치·허용 목록 교집합에서 checkout이 활성화된 저장소만 수용"""
    repository = repositories.get(project_id)
    if repository is None or not repository.workspace_checkout:
        raise HTTPException(status_code=404, detail="checkout이 승인된 프로젝트를 찾을 수 없습니다.")
    return repository
