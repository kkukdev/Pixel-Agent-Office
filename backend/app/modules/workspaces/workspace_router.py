"""인증된 프로젝트 작업의 고정 checkout 생성 및 스냅샷 메타데이터 조회"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Response
from sqlalchemy import text

from app.core import database
from app.infrastructure.github.github_checkout import CheckoutSourceError, fetch_checkout
from app.modules.projects.projects_router import ReviewableRepositories
from app.modules.projects.repository_settings import AllowedRepository
from app.modules.runtimes.contracts import ProfileId, RuntimeCommandChoice, RuntimeWorkspace
from app.modules.runtimes.runtime_profiles import load_runtime_profiles, require_project_snapshot
from app.modules.workspaces.checkout_archive import UnsafeCheckout
from app.modules.workspaces.workspace_store import (
    WorkspaceConflict, WorkspaceOwner, WorkspaceSnapshot, prepare_workspace_snapshot, read_workspace_snapshot,
)


workspace_router = APIRouter(prefix="/api/projects/{project_id}/workspaces")


def _resolve_owner(repository: AllowedRepository, task_id: UUID) -> WorkspaceOwner:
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
    if pinned != require_project_snapshot(load_runtime_profiles(), repository.project_id) or len(pinned.snapshot_sha) != 40:
        raise WorkspaceConflict("현재 승인된 40자리 커밋 SHA와 작업의 고정 스냅샷을 확인해 주세요.")
    return WorkspaceOwner(
        project_id=repository.project_id, task_id=str(task_id), repo_id=repository.repo_id,
        installation_id=repository.installation_id, workspace_id=pinned.workspace_id, base_sha=pinned.snapshot_sha,
    )


def _approved_repository(project_id: str, repositories: ReviewableRepositories) -> AllowedRepository:
    """관리 세션의 설치·허용 목록 교집합에서 checkout이 활성화된 저장소만 수용"""
    repository = repositories.get(project_id)
    if repository is None or not repository.workspace_checkout:
        raise HTTPException(status_code=404, detail="checkout이 승인된 프로젝트를 찾을 수 없습니다.")
    return repository


@workspace_router.post("/{task_id}", summary="승인된 작업의 읽기 전용 스냅샷 생성")
def create_workspace(
    project_id: ProfileId, task_id: UUID, repositories: ReviewableRepositories, response: Response,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> WorkspaceSnapshot:
    """작업에 고정한 커밋의 파일을 한 번 수집하며 성공한 재호출은 기존 스냅샷 반환"""
    if action != "workspace-checkout":
        raise HTTPException(status_code=403, detail="작업공간 생성 승인을 확인할 수 없습니다.")
    repository = _approved_repository(project_id, repositories)
    try:
        owner = _resolve_owner(repository, task_id)
        snapshot = prepare_workspace_snapshot(owner, lambda: fetch_checkout(repository, owner.base_sha))
    except WorkspaceConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from None
    except UnsafeCheckout as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    except CheckoutSourceError:
        raise HTTPException(status_code=502, detail="저장소의 읽기 권한 또는 고정 커밋 다운로드를 확인해 주세요.") from None
    except (OSError, ValueError):
        raise HTTPException(status_code=503, detail="작업공간 설정 또는 저장소 상태를 확인해 주세요.") from None
    response.headers["Cache-Control"] = "no-store"
    return snapshot


@workspace_router.get("/{task_id}", summary="승인된 작업의 봉인된 스냅샷 조회")
def read_workspace(
    project_id: ProfileId, task_id: UUID, repositories: ReviewableRepositories, response: Response,
) -> WorkspaceSnapshot:
    """호스트 경로나 파일 본문을 공개하지 않고 작업과 스냅샷 체크섬만 반환"""
    repository = _approved_repository(project_id, repositories)
    try:
        snapshot = read_workspace_snapshot(_resolve_owner(repository, task_id))
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="봉인된 작업 스냅샷을 찾을 수 없습니다.") from None
    except WorkspaceConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from None
    except (OSError, ValueError):
        raise HTTPException(status_code=503, detail="작업공간 설정 또는 저장소 상태를 확인해 주세요.") from None
    response.headers["Cache-Control"] = "no-store"
    return snapshot
