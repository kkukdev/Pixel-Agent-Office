"""프로젝트·작업별 단일 작성자와 불변 QA 체크섬을 갖는 checkout 저장소"""

import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from hashlib import file_digest
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time
from typing import Annotated, BinaryIO

from pydantic import Field

from app.core.paths import PROJECT_ROOT
from app.modules.runtimes.contracts import ExecutionId, ProfileId, RuntimeContract
from app.modules.workspaces.checkout_archive import MAX_FILES, MAX_TREE_BYTES, seal_archive, unpack_sealed_archive


WORKSPACE_ROOT = PROJECT_ROOT / "data" / "workspaces"
BaseSha = Annotated[str, Field(pattern=r"^[a-f0-9]{40}$")]
ContentSha = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class WorkspaceOwner(RuntimeContract):
    """저장소·설치·작업·고정 커밋에 한정되는 내부 경로 소유권"""

    project_id: ProfileId
    task_id: ExecutionId
    repo_id: Annotated[int, Field(gt=0)]
    installation_id: Annotated[int, Field(gt=0)]
    workspace_id: Annotated[str, Field(min_length=1, max_length=128)]
    base_sha: BaseSha


class WorkspaceSnapshot(WorkspaceOwner):
    """기존 고정 커밋과 봉인된 파일 스냅샷의 SHA-256 및 생성 시각"""

    content_sha256: ContentSha
    files: Annotated[int, Field(gt=0)]
    created_at: Annotated[int, Field(gt=0)]


class WorkspaceConflict(ValueError):
    """진행 중인 작업 또는 봉인된 스냅샷과 현재 소유권 사이의 충돌"""


def _safe_dir(path: Path, *, create: bool = False) -> Path:
    """작업공간 경로에서 심볼릭 링크나 Windows junction 우회 방지"""
    if path.resolve() != path.absolute():
        raise WorkspaceConflict("작업공간 경로를 확인해 주세요.")
    if create:
        path.mkdir(mode=0o700, exist_ok=True)
    if not path.is_dir():
        raise FileNotFoundError
    if path.resolve() != path.absolute():
        raise WorkspaceConflict("작업공간 경로를 확인해 주세요.")
    return path


def _task_dir(owner: WorkspaceOwner, *, create: bool = False) -> Path:
    """사용자 경로 없이 검증된 프로젝트·작업 식별자만 사용"""
    if create:
        _safe_dir(WORKSPACE_ROOT.parent, create=True)
    root = _safe_dir(WORKSPACE_ROOT, create=create)
    project = _safe_dir(root / owner.project_id, create=create)
    return _safe_dir(project / owner.task_id, create=create)


def _lock_file(stream: BinaryIO) -> None:
    """프로세스 종료에도 자동 회수되는 비차단 작업 잠금 획득"""
    try:
        if os.name == "nt":
            from msvcrt import LK_NBLCK, locking

            stream.seek(0)
            locking(stream.fileno(), LK_NBLCK, 1)
        else:
            from fcntl import LOCK_EX, LOCK_NB, flock

            flock(stream.fileno(), LOCK_EX | LOCK_NB)
    except OSError:
        raise WorkspaceConflict("같은 작업의 checkout이 이미 사용 중입니다.") from None


@contextmanager
def _task_lock(directory: Path) -> Iterator[None]:
    """같은 작업의 생성·임시 checkout을 직렬화하고 파일을 닫아 잠금 해제"""
    lock = directory / ".lock"
    if lock.is_symlink() or (lock.exists() and lock.resolve() != lock.absolute()):
        raise WorkspaceConflict("작업공간 잠금 경로를 확인해 주세요.")
    with lock.open("a+b") as stream:
        _lock_file(stream)
        yield


def _ordinary_file(path: Path) -> Path:
    """메타데이터나 아카이브의 링크·다른 파일 형식 차단"""
    if not path.is_file() or path.resolve() != path.absolute():
        raise WorkspaceConflict("스냅샷 파일을 확인해 주세요.")
    return path


def _digest(path: Path) -> str:
    """크기가 제한된 봉인본에서 파일 전체 SHA-256 계산"""
    with _ordinary_file(path).open("rb") as stream:
        return _stream_digest(stream)


def _stream_digest(stream: BinaryIO) -> str:
    """바이트 크기 한도 안의 봉인 ZIP 파일 핸들을 끝까지 검증"""
    if os.fstat(stream.fileno()).st_size > MAX_TREE_BYTES + MAX_FILES * 640:
        raise WorkspaceConflict("스냅샷 크기 한도를 초과했습니다.")
    return file_digest(stream, "sha256").hexdigest()


def _verified_manifest(owner: WorkspaceOwner, published: Path) -> WorkspaceSnapshot:
    """게시된 메타데이터의 작업·저장소·설치·커밋 소유권 확인"""
    with _ordinary_file(published / "manifest.json").open("rb") as metadata:
        snapshot = WorkspaceSnapshot.model_validate_json(metadata.read(4097))
    if any(getattr(snapshot, key) != value for key, value in owner.model_dump().items()):
        raise WorkspaceConflict("봉인된 스냅샷의 작업이나 커밋이 일치하지 않습니다.")
    return snapshot


def read_workspace_manifest(owner: WorkspaceOwner) -> WorkspaceSnapshot:
    """변경 후보만 빠르게 확인하며 API로 반환하기 전 봉인본 검증 필요"""
    return _verified_manifest(owner, _safe_dir(_task_dir(owner) / "sealed"))


@contextmanager
def open_workspace_archive(owner: WorkspaceOwner) -> Iterator[tuple[WorkspaceSnapshot, BinaryIO]]:
    """소유권·체크섬을 확인한 동일한 읽기 전용 파일 핸들 제공"""
    published = _safe_dir(_task_dir(owner) / "sealed")
    snapshot = _verified_manifest(owner, published)
    with _ordinary_file(published / "files.zip").open("rb") as stream:
        if _stream_digest(stream) != snapshot.content_sha256:
            raise WorkspaceConflict("봉인된 스냅샷의 내용이 변경되었습니다.")
        stream.seek(0)
        yield snapshot, stream


def read_workspace_snapshot(owner: WorkspaceOwner) -> WorkspaceSnapshot:
    """봉인본의 내용을 검증한 후 공개 메타데이터만 반환"""
    with open_workspace_archive(owner) as (snapshot, _):
        return snapshot


def prepare_workspace_snapshot(owner: WorkspaceOwner, fetch: Callable[[], bytes]) -> WorkspaceSnapshot:
    """한 작성자만 임시 경로에서 수집하고 검증을 마친 스냅샷을 원자적으로 게시"""
    task = _task_dir(owner, create=True)
    with _task_lock(task):
        published = task / "sealed"
        if published.exists() or published.is_symlink():
            return read_workspace_snapshot(owner)
        with TemporaryDirectory(prefix=".prepare-", dir=task) as scratch:
            stage = Path(scratch) / "sealed"
            stage.mkdir(mode=0o700)
            archive = stage / "files.zip"
            files = seal_archive(fetch(), archive)
            snapshot = WorkspaceSnapshot(
                **owner.model_dump(), content_sha256=_digest(archive), files=files, created_at=int(time()),
            )
            metadata = stage / "manifest.json"
            metadata.write_text(snapshot.model_dump_json(), encoding="utf-8")
            try:
                archive.chmod(0o400)
                metadata.chmod(0o400)
                stage.rename(published)
            finally:
                # 게시 전 실패 시 Windows의 읽기 전용 속성을 해제한 뒤 임시 경로 회수
                if stage.exists():
                    for path in (metadata, archive):
                        path.chmod(0o600)
        return snapshot


@contextmanager
def open_read_checkout(owner: WorkspaceOwner) -> Iterator[Path]:
    """공급자 자격 증명 없이 봉인본을 임시 읽기 경로로 제공하고 종료 뒤 제거"""
    task = _task_dir(owner)
    with _task_lock(task), TemporaryDirectory(prefix=".read-", dir=task) as scratch:
        read_workspace_snapshot(owner)
        destination = Path(scratch)
        unpack_sealed_archive(task / "sealed" / "files.zip", destination)
        # 기본 로컬 파일 쓰기 차단. Runner에는 별도 OS 읽기 전용 마운트로 제공
        files = [path for path in destination.rglob("*") if path.is_file()]
        directories = [path for path in destination.rglob("*") if path.is_dir()] + [destination]
        try:
            for path in files:
                path.chmod(0o400)
            if os.name != "nt":
                for path in directories:
                    path.chmod(0o500)
            yield destination
        finally:
            if os.name != "nt":
                for path in reversed(directories):
                    path.chmod(0o700)
            for path in files:
                if path.is_file() and not path.is_symlink():
                    path.chmod(0o600)
