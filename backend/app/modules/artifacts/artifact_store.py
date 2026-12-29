"""SQLite 메타데이터와 작업 산출물 파일의 발행·검증·만료 정리"""

import os
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from re import fullmatch
from stat import S_ISREG
from time import time
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.engine import Connection, RowMapping

from app.core import database
from app.modules.artifacts.contracts import Artifact, ArtifactSource, FILENAMES, SOURCE


MAX_FILE_BYTES = 1024 * 1024
MAX_STORE_BYTES = 128 * 1024 * 1024
MAX_ARTIFACTS = 1024
MAX_PER_TASK = 16
RETENTION_SECONDS = 7 * 24 * 60 * 60
UUID_NAME = r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"


class ArtifactLimit(ValueError):
    """개별 산출물 또는 저장소 개수·용량 한도 초과"""


class ArtifactCapacity(ArtifactLimit):
    """작업 또는 전체 저장소의 공간 사용 한도 초과"""


class ArtifactDamage(ValueError):
    """파일의 경로 형식·크기·SHA-256 불일치 또는 파일 유실"""


@dataclass(frozen=True)
class CleanupResult:
    """정리한 만료 행·고아 파일 및 재시도할 파일 수"""

    expired: int
    orphaned: int
    failed: int


def _directory(*, create: bool = False) -> Path:
    """SQLite 파일별 저장소를 결정하고 부모 링크나 Windows junction 우회 방지"""
    name = database.engine.url.database
    if not name or name == ":memory:" or name.startswith("file:"):
        raise OSError("파일 기반 산출물 데이터베이스가 필요합니다.")
    db_file = Path(os.path.abspath(name))
    # 임시·복원 DB에서 정리해도 다른 DB에 속한 파일은 건드리지 않도록 분리
    root = db_file.with_name("artifacts" if db_file.name == "pixel-agent-office.sqlite" else f"{db_file.name}.artifacts")
    if root.resolve() != root.absolute():
        raise OSError("산출물 저장소 경로를 확인해 주세요.")
    if create:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.resolve() != root.absolute() or (root.exists() and not root.is_dir()):
        raise OSError("산출물 저장소 경로를 확인해 주세요.")
    if os.name == "posix" and root.exists() and root.stat().st_mode & 0o077:
        raise OSError("산출물 저장소 접근 권한을 확인해 주세요.")
    return root


def _lock_writes(connection: Connection) -> None:
    """재시도·할당량 검사·정리 전 SQLite 쓰기 접근을 직렬화"""
    connection.execute(text("UPDATE workspace_artifacts SET size_bytes = size_bytes WHERE artifact_id = ''"))


def _metadata(row: RowMapping) -> Artifact:
    """저장소 파일명을 숨기고 검증 가능한 API 메타데이터 구성"""
    source = SOURCE.validate_json(row.source_json)
    return Artifact(artifact_id=row.artifact_id, source=source, filename=FILENAMES[source.kind],
                    sha256=row.sha256, size_bytes=row.size_bytes, created_at=row.created_at, expires_at=row.expires_at)


def _write_blob(directory: Path, artifact_id: str, data: bytes) -> None:
    """확정 경로와 동일 파일시스템에서 비공개 임시 파일을 원자적으로 게시"""
    pending = directory / f"{artifact_id}.pending"
    target = directory / f"{artifact_id}.blob"
    # 동일 작업의 복구에서 남은 임시 파일만 제거하고 원래 파일 이름으로 교체
    pending.unlink(missing_ok=True)
    try:
        with os.fdopen(os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600), "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        pending.replace(target)
        if os.name == "posix":
            descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
    finally:
        pending.unlink(missing_ok=True)


def _read_blob(directory: Path, artifact: Artifact) -> bytes:
    """일반 파일의 같은 핸들에서 최대 크기와 실제 체크섬을 검증"""
    path = directory / f"{artifact.artifact_id}.blob"
    try:
        before = path.lstat()
        if not S_ISREG(before.st_mode) or before.st_nlink != 1 or path.resolve() != path.absolute():
            raise ArtifactDamage
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(path, flags), "rb") as stream:
            opened = os.fstat(stream.fileno())
            if (not os.path.samestat(before, opened) or opened.st_nlink != 1
                or not S_ISREG(opened.st_mode) or opened.st_size != artifact.size_bytes or opened.st_size > MAX_FILE_BYTES):
                raise ArtifactDamage
            content = stream.read(MAX_FILE_BYTES + 1)
    except FileNotFoundError:
        raise ArtifactDamage from None
    if len(content) != artifact.size_bytes or sha256(content).hexdigest() != artifact.sha256:
        raise ArtifactDamage
    return content


def _require_capacity(connection: Connection, task_id: str, size: int) -> None:
    """삭제가 확인되지 않은 만료 항목까지 포함해 전체·작업별 한도 적용"""
    totals = connection.execute(text("""
        SELECT count(*) AS records, coalesce(sum(size_bytes), 0) AS bytes,
            count(CASE WHEN task_id = :task THEN 1 END) AS task_records
        FROM workspace_artifacts
    """), {"task": task_id}).one()
    if totals.records >= MAX_ARTIFACTS or totals.task_records >= MAX_PER_TASK or totals.bytes + size > MAX_STORE_BYTES:
        raise ArtifactCapacity


def publish(source: ArtifactSource, data: bytes) -> Artifact:
    """서버가 만든 고정 산출물을 저장하고 재시도에는 기존 ID와 만료 시각을 반환"""
    if len(data) > MAX_FILE_BYTES:
        raise ArtifactLimit
    source_json = source.model_dump_json()
    source_key = sha256(f"v1\n{source_json}".encode("utf-8")).hexdigest()
    digest = sha256(data).hexdigest()
    with database.engine.begin() as connection:
        _lock_writes(connection)
        now = int(time())
        directory = _directory(create=True)
        prior = connection.execute(text("SELECT * FROM workspace_artifacts WHERE source_key = :key"),
                                   {"key": source_key}).mappings().one_or_none()
        if prior is not None:
            artifact = _metadata(prior)
            if artifact.expires_at > now:
                if artifact.sha256 != digest or artifact.size_bytes != len(data):
                    raise ArtifactDamage
                try:
                    _read_blob(directory, artifact)
                except ArtifactDamage:
                    _write_blob(directory, artifact.artifact_id, data)
                return artifact
            (directory / f"{artifact.artifact_id}.blob").unlink(missing_ok=True)
            connection.execute(text("DELETE FROM workspace_artifacts WHERE artifact_id = :id"),
                               {"id": artifact.artifact_id})
        _require_capacity(connection, source.snapshot.task_id, len(data))
        row = connection.execute(text("""
            INSERT INTO workspace_artifacts
                (artifact_id, project_id, task_id, source_key, source_json, sha256, size_bytes, created_at, expires_at)
            VALUES (:id, :project, :task, :key, :source, :digest, :size, :now, :expiry)
            RETURNING *
        """), {"id": str(uuid4()), "project": source.snapshot.project_id, "task": source.snapshot.task_id,
               "key": source_key, "source": source_json, "digest": digest, "size": len(data), "now": now,
               "expiry": now + RETENTION_SECONDS}).mappings().one()
        artifact = _metadata(row)
        _write_blob(directory, artifact.artifact_id, data)
        # DB 커밋 전 중단으로 남을 수 있는 고아 파일은 만료 정리에서 회수
        return artifact


def read_metadata(project_id: str, task_id: str, artifact_id: str | None = None) -> list[Artifact]:
    """현재 시각에 유효하고 요청한 프로젝트·작업 소유의 메타데이터만 조회"""
    query = """
        SELECT * FROM workspace_artifacts
        WHERE project_id = :project AND task_id = :task AND expires_at > :now
    """
    if artifact_id is not None:
        query += " AND artifact_id = :id"
    with database.engine.connect() as connection:
        rows = connection.execute(text(query + " ORDER BY created_at DESC, rowid DESC"),
                                  {"project": project_id, "task": task_id, "id": artifact_id, "now": time()}).mappings()
        return [_metadata(row) for row in rows]


def read_payload(artifact: Artifact) -> bytes:
    """만료 전 산출물의 검증된 바이트를 메모리 한도 안에서 반환"""
    if artifact.expires_at <= time():
        raise LookupError
    try:
        payload = _read_blob(_directory(), artifact)
    except ArtifactDamage:
        if artifact.expires_at <= time():
            raise LookupError from None
        raise
    if artifact.expires_at <= time():
        raise LookupError
    return payload


def purge_expired() -> CleanupResult:
    """만료 파일과 중단된 발행만 정리하고 실패한 삭제는 다음 순회에서 재시도"""
    with database.engine.begin() as connection:
        _lock_writes(connection)
        directory = _directory()
        now = time()
        entries = dict(connection.execute(text("SELECT artifact_id, expires_at FROM workspace_artifacts")).tuples().all())
        expired: list[str] = []
        orphaned = failed = 0
        for artifact_id, expiry in entries.items():
            if expiry > now:
                continue
            if not fullmatch(UUID_NAME, artifact_id):
                failed += 1
                continue
            try:
                (directory / f"{artifact_id}.blob").unlink(missing_ok=True)
                expired.append(artifact_id)
            except OSError:
                failed += 1
        if directory.is_dir():
            for path in directory.iterdir():
                if not fullmatch(rf"{UUID_NAME}\.(?:blob|pending)", path.name):
                    continue
                if path.suffix == ".blob" and path.stem in entries:
                    continue
                try:
                    path.unlink(missing_ok=True)
                    orphaned += 1
                except OSError:
                    failed += 1
        if expired:
            connection.execute(text("DELETE FROM workspace_artifacts WHERE artifact_id = :id"),
                               [{"id": artifact_id} for artifact_id in expired])
        return CleanupResult(expired=len(expired), orphaned=orphaned, failed=failed)
