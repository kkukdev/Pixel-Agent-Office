"""별도 Preview origin의 설정과 현재 스냅샷 접근 계약"""

from dataclasses import dataclass, replace
from os import getenv
from re import fullmatch
from urllib.parse import urlsplit

from app.modules.auth.access_settings import AccessSettings, load_access_settings
from app.modules.previews.lifecycle import ImageId, PreviewJob, PreviewRun
from app.modules.projects.repository_settings import AllowedRepository
from app.modules.runtimes.contracts import ExecutionId, RuntimeContract
from app.modules.runtimes.runtime_profiles import load_runtime_profiles, require_project_snapshot
from app.modules.workspaces.workspace_store import ContentSha, WorkspaceOwner, read_workspace_manifest


@dataclass(frozen=True)
class PreviewEntry:
    """실행별 HTTPS 호스트와 오피스와 분리된 Access 설정"""

    base_domain: str
    access: AccessSettings

    def host(self, run_id: str) -> str:
        """서버 설정에서 실행별 호스트명 생성"""
        return f"{run_id}.{self.base_domain}"


class PreviewPanelState(RuntimeContract):
    """선택된 Workspace에 표시할 실행 상태와 승인된 열기 주소"""

    can_start: bool
    run: PreviewRun | None
    open_url: str | None = None


class PreviewGrant(RuntimeContract):
    """신뢰된 게이트웨이가 컨테이너와 산출물에 대조할 최소 메타데이터"""

    run_id: ExecutionId
    task_id: ExecutionId
    builder_image_id: ImageId
    content_sha256: ContentSha
    output_sha256: ContentSha
    expires_at: int


def load_preview_entry() -> PreviewEntry | None:
    """별도 호스트와 별도 Access AUD를 명시한 배포만 활성화"""
    base = getenv("PREVIEW_BASE_DOMAIN", "").strip().lower()
    audience = getenv("PREVIEW_ACCESS_AUDIENCE", "").strip()
    label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    if len(base) > 216 or not fullmatch(rf"{label}(?:\.{label})*\.[a-z][a-z0-9-]{{1,62}}", base) or not audience:
        return None
    try:
        office = urlsplit(getenv("GITHUB_AUTH_REDIRECT_URI", "")).hostname
        settings = load_access_settings()
    except (RuntimeError, ValueError):
        return None
    if not office or office == base or office.endswith("." + base) or base.endswith("." + office) or settings.audience == audience:
        return None
    return PreviewEntry(base, replace(settings, audience=audience))


def matches_current_preview(job: PreviewJob, repository: AllowedRepository | None) -> bool:
    """실행 승인의 설치·이미지·고정 커밋·봉인 SHA를 현재 정책과 대조"""
    approval = job.approval
    if (repository is None or not repository.workspace_checkout
        or (repository.repo_id, repository.installation_id, repository.preview_builder_image_id)
        != (approval.repo_id, approval.installation_id, approval.builder_image_id)):
        return False
    try:
        approved = require_project_snapshot(load_runtime_profiles(), repository.project_id)
        if (approved.workspace_id, approved.snapshot_sha) != (approval.workspace_id, approval.base_sha):
            return False
        owner = WorkspaceOwner.model_validate(approval.model_dump(include=set(WorkspaceOwner.model_fields)))
        return read_workspace_manifest(owner).content_sha256 == approval.content_sha256
    except (OSError, ValueError):
        return False
