"""호스트가 승인한 빌드 입력과 작업별 봉인 ZIP 검증"""

import json
import os
import re
from dataclasses import dataclass
from hashlib import file_digest
from pathlib import Path
from stat import S_IFMT, S_IFREG
from time import time
from zipfile import ZIP_STORED, ZipFile

PROFILE = "vite-static-v1"
SNAPSHOT_FIELDS = ("project_id", "task_id", "repo_id", "installation_id", "workspace_id", "base_sha", "content_sha256")
PRIVATE = {".codex", ".agy", ".antigravity", ".kube", ".azure", "auth.json", "node_modules"}


class InvalidPreviewInput(ValueError):
    """승인 계약이나 봉인 스냅샷이 고정 빌드 범위에 들지 않는 경우"""


@dataclass(frozen=True)
class PreviewApproval:
    """검증한 로컬 이미지 ID와 빌드 입력을 이루는 승인 메타데이터"""

    identity: dict[str, str | int]
    builder_image_id: str
    expires_at: int


def read_input_json(path: Path) -> dict:
    """일반 파일에서 최대 4 KiB의 승인 또는 봉인 메타데이터 조회"""
    if path.resolve() != path.absolute() or path.is_symlink() or not path.is_file():
        raise InvalidPreviewInput
    with path.open("rb") as stream:
        data = stream.read(4097)
    if len(data) > 4096:
        raise InvalidPreviewInput
    payload = json.loads(data)
    if not isinstance(payload, dict):
        raise InvalidPreviewInput
    return payload


def read_approval(path: Path) -> PreviewApproval:
    """고정 프로필·이미지 ID·프로젝트·스냅샷·승인 만료 검증"""
    data = read_input_json(path)
    if set(data) != {*SNAPSHOT_FIELDS, "profile", "builder_image_id", "expires_at"} or data["profile"] != PROFILE:
        raise InvalidPreviewInput
    formats = {
        "project_id": r"[a-z0-9][a-z0-9-]{0,63}", "task_id": r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}",
        "base_sha": r"[a-f0-9]{40}", "content_sha256": r"[a-f0-9]{64}", "builder_image_id": r"sha256:[a-f0-9]{64}",
    }
    if any(not isinstance(data[key], str) or not re.fullmatch(pattern, data[key]) for key, pattern in formats.items()):
        raise InvalidPreviewInput
    if any(type(data[key]) is not int or data[key] <= 0 for key in ("repo_id", "installation_id")):
        raise InvalidPreviewInput
    now = int(time())
    if (type(data["expires_at"]) is not int or not now < data["expires_at"] <= now + 300
        or not isinstance(data["workspace_id"], str) or not 0 < len(data["workspace_id"]) <= 128):
        raise InvalidPreviewInput
    return PreviewApproval({key: data[key] for key in SNAPSHOT_FIELDS}, data["builder_image_id"], data["expires_at"])


def stage_snapshot(directory: Path, target: Path, approval: PreviewApproval) -> None:
    """승인된 체크섬과 동일한 ZIP 핸들에서 일반 파일만 전용 임시 경로로 복사"""
    from checkout_archive import MAX_FILES, MAX_TREE_BYTES

    if directory.resolve() != directory.absolute() or {entry.name for entry in directory.iterdir()} != {"manifest.json", "files.zip"}:
        raise InvalidPreviewInput
    manifest = read_input_json(directory / "manifest.json")
    if set(manifest) != {*SNAPSHOT_FIELDS, "files", "created_at"} or any(
        type(manifest[key]) is not type(value) or manifest[key] != value for key, value in approval.identity.items()
    ) or type(manifest["files"]) is not int or not 0 < manifest["files"] <= MAX_FILES:
        raise InvalidPreviewInput
    source = directory / "files.zip"
    if not source.is_file() or source.is_symlink() or source.resolve() != source.absolute():
        raise InvalidPreviewInput
    with source.open("rb") as stream:
        if os.fstat(stream.fileno()).st_size > MAX_TREE_BYTES + MAX_FILES * 640:
            raise InvalidPreviewInput
        if file_digest(stream, "sha256").hexdigest() != approval.identity["content_sha256"]:
            raise InvalidPreviewInput
        stream.seek(0)
        with ZipFile(stream) as archive:
            _copy_files(archive, manifest["files"], target)
    if not (target / "index.html").is_file():
        raise InvalidPreviewInput


def _copy_files(archive: ZipFile, count: int, target: Path) -> None:
    """봉인 포맷·용량을 재검증하고 인증 파일과 설치 디렉터리를 제외"""
    from checkout_archive import MAX_FILE_BYTES, MAX_TREE_BYTES, checkout_path_parts, is_private_checkout_path

    entries = archive.infolist()
    if len(entries) != count or sum(entry.file_size for entry in entries) > MAX_TREE_BYTES:
        raise InvalidPreviewInput
    names: set[str] = set()
    for entry in entries:
        name = entry.orig_filename
        parts = checkout_path_parts(name)
        if (name != "/".join(parts) or name in names or S_IFMT(entry.external_attr >> 16) not in (0, S_IFREG)
            or entry.compress_type != ZIP_STORED or not 0 <= entry.file_size <= MAX_FILE_BYTES
            or entry.compress_size != entry.file_size):
            raise InvalidPreviewInput
        names.add(name)
        if is_private_checkout_path(parts) or any(part in PRIVATE or part.endswith(".env") for part in map(str.casefold, parts)):
            continue
        destination = target.joinpath(*parts)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as output:
            output.write(archive.read(entry))
