"""봉인 ZIP에서 읽기 전용 트리·텍스트 및 파일별 차이 조회"""

from collections.abc import Iterator
from contextlib import contextmanager
from difflib import unified_diff
from stat import S_IFMT, S_IFREG
from typing import Literal
from zipfile import BadZipFile, ZIP_STORED, ZipFile, ZipInfo

from app.modules.runtimes.contracts import RuntimeContract
from app.modules.workspaces.checkout_archive import (
    MAX_FILE_BYTES, MAX_FILES, MAX_TREE_BYTES, UnsafeCheckout, checkout_path_parts, is_private_checkout_path,
)
from app.modules.workspaces.workspace_store import WorkspaceConflict, WorkspaceOwner, WorkspaceSnapshot, open_workspace_archive


MAX_TEXT_BYTES = 128 * 1024
MAX_DIFF_LINES = 1000
MAX_PATCH_BYTES = 256 * 1024
PRIVATE_READ_NAMES = {".codex", ".antigravity", ".agy", ".kube", ".azure", ".pypirc", ".git-credentials", "auth.json"}


class WorkspaceContentLimit(ValueError):
    """본문 또는 차이 계산의 크기 한도 초과"""


class WorkspaceUnsupportedText(ValueError):
    """바이너리 또는 UTF-8이 아닌 스냅샷 파일"""


class WorkspaceTreeEntry(RuntimeContract):
    """스냅샷 상대 경로의 즉시 하위 항목과 파일 크기"""

    path: str
    kind: Literal["directory", "file"]
    size_bytes: int | None = None


class WorkspaceTree(RuntimeContract):
    """동일 체크섬에 고정된 디렉터리의 즉시 하위 항목 목록"""

    snapshot: WorkspaceSnapshot
    path: str
    entries: list[WorkspaceTreeEntry]


class WorkspaceTextFile(RuntimeContract):
    """렌더링 전 인코딩·용량을 제한한 순수 UTF-8 본문"""

    snapshot: WorkspaceSnapshot
    path: str
    content: str
    size_bytes: int


class WorkspaceFileDiff(RuntimeContract):
    """승인된 두 스냅샷의 동일 경로에 대한 변경 유형과 unified diff"""

    snapshot: WorkspaceSnapshot
    base_snapshot: WorkspaceSnapshot
    path: str
    change: Literal["added", "deleted", "modified", "unchanged"]
    patch: str


def _private_read_path(parts: tuple[str, ...]) -> bool:
    """이전 봉인본에도 현재 탐색용 민감 경로 제외 정책 적용"""
    return is_private_checkout_path(parts) or any(
        part in PRIVATE_READ_NAMES or part.endswith((".env", ".tfstate", ".jks"))
        for part in map(str.casefold, parts)
    )


def _lookup_path(path: str) -> str:
    """정규 상대 경로만 수용하고 민감 파일은 없는 항목과 동일하게 처리"""
    parts = checkout_path_parts(path)
    if "/".join(parts) != path or not path.isprintable():
        raise UnsafeCheckout("스냅샷 상대 경로를 확인해 주세요.")
    if _private_read_path(parts):
        raise FileNotFoundError
    return path


def _visible_entries(archive: ZipFile, snapshot: WorkspaceSnapshot) -> dict[str, ZipInfo]:
    """ZIP의 일반 파일 목록과 용량을 재검증하고 민감 경로를 열람 대상에서 제외"""
    entries = archive.infolist()
    if len(entries) != snapshot.files or len(entries) > MAX_FILES or sum(entry.file_size for entry in entries) > MAX_TREE_BYTES:
        raise WorkspaceConflict("봉인된 파일 목록이 일치하지 않습니다.")
    visible = {}
    names = set()
    for entry in entries:
        name = entry.orig_filename
        parts = checkout_path_parts(name)
        if (
            name in names or name != "/".join(parts) or entry.compress_type != ZIP_STORED
            or S_IFMT(entry.external_attr >> 16) not in (0, S_IFREG)
            or not 0 <= entry.file_size <= MAX_FILE_BYTES or entry.compress_size != entry.file_size
        ):
            raise WorkspaceConflict("봉인된 파일 형식을 확인해 주세요.")
        names.add(name)
        if name.isprintable() and not _private_read_path(parts):
            visible[name] = entry
    return visible


@contextmanager
def _open_snapshot(owner: WorkspaceOwner, content_sha256: str) -> Iterator[tuple[WorkspaceSnapshot, ZipFile, dict[str, ZipInfo]]]:
    """검증한 동일 체크섬의 파일만 ZIP에서 직접 읽도록 제한"""
    try:
        with open_workspace_archive(owner) as (snapshot, stream):
            if snapshot.content_sha256 != content_sha256:
                raise WorkspaceConflict("요청한 스냅샷 체크섬이 일치하지 않습니다.")
            with ZipFile(stream) as archive:
                yield snapshot, archive, _visible_entries(archive, snapshot)
    except (BadZipFile, RuntimeError, UnicodeError, EOFError, UnsafeCheckout) as error:
        raise WorkspaceConflict("봉인된 ZIP을 읽을 수 없습니다.") from error


def read_workspace_tree(owner: WorkspaceOwner, content_sha256: str, path: str) -> WorkspaceTree:
    """루트 또는 승인된 디렉터리의 즉시 하위 경로를 이름순으로 조회"""
    prefix = f"{_lookup_path(path)}/" if path else ""
    with _open_snapshot(owner, content_sha256) as (snapshot, _, files):
        children: dict[str, WorkspaceTreeEntry] = {}
        for name, entry in files.items():
            if name.startswith(prefix):
                first, separator, _ = name[len(prefix):].partition("/")
                child = prefix + first
                children[child] = WorkspaceTreeEntry(path=child, kind="directory" if separator else "file",
                                                     size_bytes=None if separator else entry.file_size)
        if path and not children:
            raise FileNotFoundError
        return WorkspaceTree(snapshot=snapshot, path=path, entries=sorted(children.values(), key=lambda entry: (entry.kind, entry.path)))


def _read_text(archive: ZipFile, entry: ZipInfo) -> str:
    """정해진 크기의 UTF-8 텍스트만 반환하고 널 문자·바이너리 차단"""
    if entry.file_size > MAX_TEXT_BYTES:
        raise WorkspaceContentLimit("텍스트 파일 열람 크기 한도를 초과했습니다.")
    with archive.open(entry) as stream:
        data = stream.read(MAX_TEXT_BYTES + 1)
    if len(data) != entry.file_size:
        raise WorkspaceConflict("봉인된 파일의 크기가 일치하지 않습니다.")
    try:
        content = data.decode("utf-8")
    except UnicodeDecodeError:
        raise WorkspaceUnsupportedText("UTF-8 텍스트 파일만 열람할 수 있습니다.") from None
    if any((ord(char) < 32 and char not in "\t\r\n") or 127 <= ord(char) < 160 for char in content):
        raise WorkspaceUnsupportedText("제어 문자가 포함된 파일은 열람할 수 없습니다.")
    return content


def read_workspace_file(owner: WorkspaceOwner, content_sha256: str, path: str) -> WorkspaceTextFile:
    """정규 상대 경로의 파일 한 건을 스냅샷에서 직접 읽기"""
    path = _lookup_path(path)
    with _open_snapshot(owner, content_sha256) as (snapshot, archive, files):
        entry = files.get(path)
        if entry is None:
            raise FileNotFoundError
        return WorkspaceTextFile(snapshot=snapshot, path=path, content=_read_text(archive, entry), size_bytes=entry.file_size)


def _diff_lines(content: str | None) -> list[str]:
    """LF 줄 경계를 보존하고 비교 전 줄 수 상한으로 계산량 제한"""
    if not content:
        return []
    parts = content.split("\n", MAX_DIFF_LINES + 1)
    lines = [line + "\n" for line in parts[:-1]]
    if parts[-1]:
        lines.append(parts[-1])
    if len(lines) > MAX_DIFF_LINES:
        raise WorkspaceContentLimit("파일 차이의 줄 수 한도를 초과했습니다.")
    return lines


def read_workspace_diff(
    owner: WorkspaceOwner, content_sha256: str, base: WorkspaceOwner, base_content_sha256: str, path: str,
) -> WorkspaceFileDiff:
    """두 검증된 ZIP의 동일 경로를 비교하며 파일 추가·삭제와 마지막 줄바꿈 보존"""
    if (owner.project_id, owner.repo_id, owner.installation_id, owner.workspace_id) != (
        base.project_id, base.repo_id, base.installation_id, base.workspace_id,
    ):
        raise FileNotFoundError
    path = _lookup_path(path)
    with _open_snapshot(base, base_content_sha256) as (before, archive, files):
        old = _read_text(archive, files[path]) if path in files else None
    with _open_snapshot(owner, content_sha256) as (after, archive, files):
        new = _read_text(archive, files[path]) if path in files else None
    if old is None and new is None:
        raise FileNotFoundError
    change = "added" if old is None else "deleted" if new is None else "modified" if old != new else "unchanged"
    patch = ""
    if old != new:
        lines = unified_diff(_diff_lines(old), _diff_lines(new), "/dev/null" if old is None else f"a/{path}",
                             "/dev/null" if new is None else f"b/{path}")
        patch = "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n" for line in lines)
        if len(patch.encode("utf-8")) > MAX_PATCH_BYTES:
            raise WorkspaceContentLimit("파일 차이의 응답 크기 한도를 초과했습니다.")
    return WorkspaceFileDiff(snapshot=after, base_snapshot=before, path=path, change=change, patch=patch)
