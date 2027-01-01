"""다운로드 메타데이터와 서버가 검증한 산출물의 원본 참조"""

from typing import Annotated, Literal

from pydantic import Field, TypeAdapter

from app.modules.previews.lifecycle import Status
from app.modules.runtimes.contracts import ExecutionId, RuntimeContract
from app.modules.workspaces.workspace_store import ContentSha, WorkspaceOwner, WorkspaceSnapshot


class ArtifactSnapshot(WorkspaceOwner):
    """커밋·설치·작업에 속한 봉인본의 파일 내용 식별자"""

    content_sha256: ContentSha

    @classmethod
    def from_workspace(cls, snapshot: WorkspaceSnapshot) -> "ArtifactSnapshot":
        """검증된 Workspace에서 보관에 필요한 참조만 추출"""
        return cls.model_validate(snapshot.model_dump(include=set(cls.model_fields)))


class DiffSource(RuntimeContract):
    """원본과 비교 기준 두 봉인본에 대한 접근권이 필요한 diff"""

    kind: Literal["workspace_diff"] = "workspace_diff"
    snapshot: ArtifactSnapshot
    base_snapshot: ArtifactSnapshot
    path: Annotated[str, Field(min_length=1, max_length=240)]


class PreviewReportSource(RuntimeContract):
    """같은 Preview 실행과 스냅샷에 연결된 시점별 상태 리포트"""

    kind: Literal["preview_report"] = "preview_report"
    snapshot: ArtifactSnapshot
    run_id: ExecutionId
    status: Status


ArtifactSource = Annotated[DiffSource | PreviewReportSource, Field(discriminator="kind")]
SOURCE = TypeAdapter(ArtifactSource)
FILENAMES = {"workspace_diff": "workspace.diff", "preview_report": "preview-report.json"}


class Artifact(RuntimeContract):
    """다운로드의 보관 기한과 크기·체크섬을 대조할 공개 메타데이터"""

    artifact_id: ExecutionId
    source: ArtifactSource
    filename: str
    sha256: ContentSha
    size_bytes: Annotated[int, Field(ge=0)]
    created_at: int
    expires_at: int
