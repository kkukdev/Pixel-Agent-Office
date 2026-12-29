"""관리자가 확인한 봉인 스냅샷과 고정 정적 빌드 프로필의 전달 계약"""

from time import time
from typing import Annotated, Literal

from pydantic import Field

from app.modules.runtimes.contracts import RuntimeContract
from app.modules.workspaces.workspace_store import ContentSha, WorkspaceOwner, WorkspaceSnapshot


class PreviewApprovalRequest(RuntimeContract):
    """사용자가 확인한 스냅샷 체크섬과 선택한 고정 빌드 프로필"""

    profile: Literal["vite-static-v1"]
    content_sha256: ContentSha


class PreviewBuildApproval(WorkspaceOwner):
    """운영자가 단건 빌더에 전달할 작업·봉인본·로컬 이미지·만료 정보"""

    profile: Literal["vite-static-v1"]
    content_sha256: ContentSha
    builder_image_id: Annotated[str, Field(pattern=r"^sha256:[a-f0-9]{64}$")]
    expires_at: int


def issue_preview_approval(snapshot: WorkspaceSnapshot, image_id: str) -> PreviewBuildApproval:
    """검증된 현재 봉인본에만 5분짜리 호스트 전달용 승인 자료 생성"""
    return PreviewBuildApproval(
        **snapshot.model_dump(exclude={"files", "created_at"}), profile="vite-static-v1",
        builder_image_id=image_id, expires_at=int(time()) + 300,
    )
