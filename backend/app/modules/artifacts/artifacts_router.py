"""승인된 Workspace diff·Preview 리포트의 보관과 다운로드 HTTP 진입점"""

from base64 import b64encode
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Response
from pydantic import Field
from sqlalchemy.exc import SQLAlchemyError

from app.core import database
from app.modules.artifacts.artifact_store import ArtifactCapacity, ArtifactDamage, ArtifactLimit, publish, read_metadata, read_payload
from app.modules.artifacts.contracts import Artifact, ArtifactSnapshot, DiffSource, PreviewReportSource
from app.modules.previews.lifecycle import read_job_for_repository
from app.modules.projects.projects_router import ReviewableRepositories
from app.modules.projects.repository_settings import AllowedRepository
from app.modules.runtimes.contracts import ExecutionId, ProfileId, RuntimeContract
from app.modules.runtimes.runtime_profiles import RuntimeProfileError, RuntimeProfileSettings, load_runtime_profiles
from app.modules.workspaces.checkout_archive import UnsafeCheckout
from app.modules.workspaces.workspace_access import approved_repository, resolve_owner
from app.modules.workspaces.workspace_read import WorkspaceContentLimit, WorkspaceUnsupportedText, read_workspace_diff
from app.modules.workspaces.workspace_store import ContentSha, WorkspaceConflict, read_workspace_manifest, read_workspace_snapshot


artifact_router = APIRouter(prefix="/api/projects/{project_id}/workspaces/{task_id}/artifacts")
ActionHeader = Annotated[str | None, Header(alias="X-Office-Action")]


class DiffExport(RuntimeContract):
    """현재·기준 봉인 체크섬과 승인된 상대 파일 한 건 지정"""

    content_sha256: ContentSha
    base_task_id: ExecutionId
    base_content_sha256: ContentSha
    path: Annotated[str, Field(min_length=1, max_length=240)]


class PreviewReportExport(RuntimeContract):
    """기존 Preview 실행과 발행하려는 봉인본 지정"""

    content_sha256: ContentSha
    run_id: ExecutionId


@contextmanager
def _scope(project_id: str, repositories: ReviewableRepositories) -> Iterator[tuple[AllowedRepository, RuntimeProfileSettings]]:
    """승인된 프로젝트에서만 저장소를 사용하고 파일 경로·설정 원문은 오류에서 제외"""
    repository = approved_repository(project_id, repositories)
    try:
        yield repository, load_runtime_profiles()
    except (FileNotFoundError, LookupError):
        raise HTTPException(status_code=404, detail="접근 가능한 산출물 또는 스냅샷을 찾을 수 없습니다.") from None
    except ArtifactDamage:
        raise HTTPException(status_code=409, detail="보관 파일의 크기 또는 체크섬을 확인할 수 없습니다.") from None
    except WorkspaceConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from None
    except ArtifactCapacity:
        raise HTTPException(status_code=409, detail="산출물 보관 한도에 도달했습니다.") from None
    except (ArtifactLimit, WorkspaceContentLimit):
        raise HTTPException(status_code=413, detail="산출물 생성 크기 한도를 초과했습니다.") from None
    except WorkspaceUnsupportedText:
        raise HTTPException(status_code=415, detail="UTF-8 텍스트 파일만 비교할 수 있습니다.") from None
    except UnsafeCheckout:
        raise HTTPException(status_code=422, detail="허용된 Workspace 상대 파일 경로를 지정해 주세요.") from None
    except (OSError, SQLAlchemyError, ValueError):
        raise HTTPException(status_code=503, detail="산출물 저장소 또는 Workspace 설정을 확인해 주세요.") from None


def _allow_snapshot(reference: ArtifactSnapshot, repository: AllowedRepository, policy: RuntimeProfileSettings) -> bool:
    """현재 프로젝트 정책과 봉인 소유권에서 발행 시점의 원본 접근이 유지되는지 확인"""
    try:
        owner = resolve_owner(repository, UUID(reference.task_id), policy, allow_history=True)
        return ArtifactSnapshot.from_workspace(read_workspace_manifest(owner)) == reference
    except (FileNotFoundError, RuntimeProfileError, WorkspaceConflict):
        return False
    except HTTPException as error:
        if error.status_code == 404:
            return False
        raise


def _accessible(project_id: str, task_id: UUID, repositories: ReviewableRepositories, artifact_id: UUID | None = None) -> list[Artifact]:
    """목록·메타데이터·파일 요청마다 원본 및 비교 기준 접근권 재검증"""
    with _scope(project_id, repositories) as (repository, policy):
        permitted: dict[ArtifactSnapshot, bool] = {}
        result = []
        for artifact in read_metadata(project_id, str(task_id), str(artifact_id) if artifact_id else None):
            source = artifact.source
            refs = (source.snapshot, source.base_snapshot) if isinstance(source, DiffSource) else (source.snapshot,)
            for ref in refs:
                if ref not in permitted:
                    permitted[ref] = _allow_snapshot(ref, repository, policy)
            if all(permitted[ref] for ref in refs):
                result.append(artifact)
        return result


def _get(project_id: str, task_id: UUID, artifact_id: UUID, repositories: ReviewableRepositories) -> Artifact:
    """다른 작업·프로젝트·권한 회수·만료 산출물에 동일한 404 반환"""
    artifacts = _accessible(project_id, task_id, repositories, artifact_id)
    if not artifacts:
        raise HTTPException(status_code=404, detail="접근 가능한 산출물을 찾을 수 없습니다.")
    return artifacts[0]


@artifact_router.post("/diff", summary="승인된 두 스냅샷의 diff 보관")
def export_diff(
    project_id: ProfileId, task_id: UUID, request: DiffExport, repositories: ReviewableRepositories, response: Response,
    action: ActionHeader = None,
) -> Artifact:
    """기존 Workspace diff 검증으로 생성한 한 파일의 패치만 보관"""
    if action != "artifact-export-diff":
        raise HTTPException(status_code=403, detail="diff 보관 요청을 확인할 수 없습니다.")
    with _scope(project_id, repositories) as (repository, policy):
        owner = resolve_owner(repository, task_id, policy, allow_history=True)
        base = resolve_owner(repository, UUID(request.base_task_id), policy, allow_history=True)
        diff = read_workspace_diff(owner, request.content_sha256, base, request.base_content_sha256, request.path)
        source = DiffSource(snapshot=ArtifactSnapshot.from_workspace(diff.snapshot),
                            base_snapshot=ArtifactSnapshot.from_workspace(diff.base_snapshot), path=diff.path)
        result = publish(source, diff.patch.encode("utf-8"))
    response.headers["Cache-Control"] = "no-store"
    return result


@artifact_router.post("/preview-report", summary="같은 스냅샷의 Preview 실행 리포트 보관")
def export_preview_report(
    project_id: ProfileId, task_id: UUID, request: PreviewReportExport, repositories: ReviewableRepositories,
    response: Response, action: ActionHeader = None,
) -> Artifact:
    """기존 상태·시각·체크섬 계약으로만 준비 또는 종료 상태 리포트 생성"""
    if action != "artifact-export-preview-report":
        raise HTTPException(status_code=403, detail="Preview 리포트 보관 요청을 확인할 수 없습니다.")
    with _scope(project_id, repositories) as (repository, policy):
        owner = resolve_owner(repository, task_id, policy, allow_history=True)
        snapshot = ArtifactSnapshot.from_workspace(read_workspace_snapshot(owner))
        with database.engine.begin() as connection:
            job = read_job_for_repository(connection, task_id=str(task_id), project_id=project_id, repo_id=repository.repo_id,
                                          installation_id=repository.installation_id, run_id=request.run_id)
        fields = set(ArtifactSnapshot.model_fields)
        if (snapshot.content_sha256 != request.content_sha256
            or job.approval.model_dump(include=fields) != snapshot.model_dump()):
            raise WorkspaceConflict("같은 봉인 스냅샷의 Preview 실행을 선택해 주세요.")
        if job.run.status in ("queued", "building", "checking", "stopping"):
            raise WorkspaceConflict("Preview 준비 또는 정리 완료 뒤 리포트를 보관할 수 있습니다.")
        source = PreviewReportSource(snapshot=snapshot, run_id=job.run.run_id, status=job.run.status)
        # 원시 stdout, 승인 파일 및 호스트 환경 대신 고정 수명주기 데이터만 직렬화
        result = publish(source, job.run.model_dump_json().encode("utf-8"))
    response.headers["Cache-Control"] = "no-store"
    return result


@artifact_router.get("", summary="현재 접근 가능한 작업 산출물 목록")
def list_artifacts(project_id: ProfileId, task_id: UUID, repositories: ReviewableRepositories, response: Response) -> list[Artifact]:
    """파일 데이터 없이 유효한 산출물 메타데이터 목록 반환"""
    response.headers["Cache-Control"] = "no-store"
    return _accessible(project_id, task_id, repositories)


@artifact_router.get("/{artifact_id}", summary="산출물 메타데이터 조회")
def get_artifact(
    project_id: ProfileId, task_id: UUID, artifact_id: UUID, repositories: ReviewableRepositories, response: Response,
) -> Artifact:
    """요청 범위에서 크기·체크섬·스냅샷·보관 기한 반환"""
    response.headers["Cache-Control"] = "no-store"
    return _get(project_id, task_id, artifact_id, repositories)


@artifact_router.get("/{artifact_id}/download", response_class=Response, summary="보관 산출물 첨부 다운로드")
def download_artifact(project_id: ProfileId, task_id: UUID, artifact_id: UUID, repositories: ReviewableRepositories) -> Response:
    """권한과 파일 체크섬을 확인한 동일 바이트를 다운로드 전용 응답으로 반환"""
    artifact = _get(project_id, task_id, artifact_id, repositories)
    try:
        payload = read_payload(artifact)
    except LookupError:
        raise HTTPException(status_code=404, detail="접근 가능한 산출물을 찾을 수 없습니다.") from None
    except ArtifactDamage:
        raise HTTPException(status_code=409, detail="보관 파일의 크기 또는 체크섬을 확인할 수 없습니다.") from None
    except OSError:
        raise HTTPException(status_code=503, detail="산출물 저장소를 확인해 주세요.") from None
    digest = b64encode(bytes.fromhex(artifact.sha256)).decode("ascii")
    return Response(payload, media_type="application/octet-stream", headers={
        "Content-Disposition": f'attachment; filename="{artifact.filename}"',
        "Content-Digest": f"sha-256=:{digest}:",
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    })
