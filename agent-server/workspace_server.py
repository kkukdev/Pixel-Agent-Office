"""봉인 작업공간의 단일 고정 파일만 읽는 네트워크 격리 검증 Runner"""

import json
import os
import re
import sys
from hashlib import file_digest
from http import HTTPStatus
from http.server import HTTPServer
from pathlib import Path
from socket import socket
from time import time
from zipfile import BadZipFile, ZipFile

from server import MAX_FIXTURE_BYTES, SOCKET_TIMEOUT_SECONDS, RunnerRequestHandler, attempt_status, parse_attempt


WORKSPACE = Path("/workspace")
TOKEN_FILE = Path("/run/secrets/workspace_runner_token")
RUN_PATH = "/internal/workspace/read"
STATUS_PATH = "/internal/workspace/status"
MAX_ARCHIVE_BYTES = 51 * 1024 * 1024
IDENTITY = ("project_id", "repo_id", "installation_id", "content_sha256")
FORBIDDEN = (
    "/app/data", "/app/config", "/app/secrets", "/agy-home", "/codex-home",
    "/var/run/docker.sock", "/run/docker.sock", "/run/podman/podman.sock",
)
SYSTEM_MOUNTS = {
    "/", "/etc/hosts", "/etc/hostname", "/etc/resolv.conf", "/proc", "/sys", "/sys/fs/cgroup",
    "/dev", "/dev/pts", "/dev/mqueue", "/dev/shm", "/proc/bus", "/proc/fs", "/proc/irq", "/proc/sys",
    "/proc/sysrq-trigger", "/proc/acpi", "/proc/interrupts", "/proc/kcore", "/proc/keys",
    "/proc/latency_stats", "/proc/sched_debug", "/proc/timer_list", "/proc/scsi", "/sys/firmware",
    "/sys/devices/virtual/powercap",
}


def require_isolation(directory: Path, token_file: Path) -> None:
    """Linux 비루트·읽기 전용 작업 마운트와 외부 네트워크·운영 자격 증명 격리 검사"""
    if sys.platform != "linux" or os.geteuid() == 0:
        raise ValueError
    if not all(os.statvfs(path).f_flag & os.ST_RDONLY for path in (Path("/"), directory, token_file)):
        raise ValueError
    mounts = [row.split()[4] for row in Path("/proc/self/mountinfo").read_text(encoding="utf-8").splitlines()]
    required = {str(directory), str(token_file)}
    # 시스템 마운트 하위에도 임의 호스트 마운트를 허용하지 않는 고정 목록 적용
    if any(mounts.count(path) != 1 for path in required) or set(mounts) - (SYSTEM_MOUNTS | required):
        raise ValueError
    process_status = Path("/proc/self/status").read_text(encoding="utf-8")
    if not re.search(r"^CapEff:\s+0+$", process_status, re.M) or not re.search(r"^NoNewPrivs:\s+1$", process_status, re.M):
        raise ValueError
    if {entry.name for entry in Path("/sys/class/net").iterdir()} != {"lo"}:
        raise ValueError
    if any(Path(path).exists() or Path(path).is_symlink() for path in FORBIDDEN):
        raise ValueError
    if {entry.name for entry in token_file.parent.iterdir()} != {token_file.name} or token_file.is_symlink():
        raise ValueError


def read_manifest(directory: Path) -> dict:
    """작업공간 루트의 스냅샷 식별자와 봉인 ZIP만 수용"""
    if directory.resolve() != directory.absolute() or {entry.name for entry in directory.iterdir()} != {"manifest.json", "files.zip"}:
        raise ValueError
    manifest_file = directory / "manifest.json"
    archive = directory / "files.zip"
    if any(path.is_symlink() or not path.is_file() for path in (manifest_file, archive)):
        raise ValueError
    with manifest_file.open("rb") as stream:
        manifest = json.loads(stream.read(4097))
    if not isinstance(manifest, dict) or set(manifest) != {
        *IDENTITY, "task_id", "workspace_id", "base_sha", "files", "created_at",
    }:
        raise ValueError
    formats = {
        "project_id": r"[a-z0-9][a-z0-9-]{0,63}", "task_id": r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}",
        "base_sha": r"[a-f0-9]{40}", "content_sha256": r"[a-f0-9]{64}",
    }
    if any(not isinstance(manifest[key], str) or not re.fullmatch(pattern, manifest[key]) for key, pattern in formats.items()):
        raise ValueError
    if any(type(manifest[key]) is not int or manifest[key] <= 0 for key in ("repo_id", "installation_id", "files", "created_at")):
        raise ValueError
    if not isinstance(manifest["workspace_id"], str) or not 0 < len(manifest["workspace_id"]) <= 128:
        raise ValueError
    return manifest


class WorkspaceRequestHandler(RunnerRequestHandler):
    """공통 루프백 인증 후 정확히 한 건의 읽기 검증만 접수"""

    server: "WorkspaceRunner"
    request_paths = (RUN_PATH, STATUS_PATH)
    max_request_bytes = 4096

    def _dispatch(self, request: object) -> None:
        """승인·마운트·작업 불일치 시 파일을 열기 전에 요청 거절"""
        try:
            if self.path == STATUS_PATH:
                if not isinstance(request, dict) or set(request) != {"attempt"}:
                    raise ValueError
                result = self.server.status(request["attempt"])
            else:
                result = self.server.execute(request)
        except ValueError:
            self._respond(HTTPStatus.FORBIDDEN, {"error": "permission_denied"})
            return
        self._respond(HTTPStatus.OK, result)


class WorkspaceRunner(HTTPServer):
    """한 작업의 OS 읽기 전용 봉인 ZIP을 검증하고 workspace.txt만 읽는 서버"""

    def __init__(self, address: tuple[str, int], token: str, directory: Path) -> None:
        """요청 수신 전에 루프백·마운트 소유권 확인"""
        if address[0] != "127.0.0.1" or not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", token):
            raise ValueError
        self.authorization = f"Bearer {token}"
        self.directory = directory
        self.manifest = read_manifest(directory)
        self.used = False
        self.result: dict | None = None
        super().__init__(address, WorkspaceRequestHandler)

    def get_request(self) -> tuple[socket, tuple[str, int]]:
        """불완전한 내부 요청이 읽기 채널을 장기 점유하지 않도록 제한"""
        connection, address = super().get_request()
        connection.settimeout(SOCKET_TIMEOUT_SECONDS)
        return connection, address

    def _authorize(self, request: dict) -> None:
        """권한 모드와 현재 마운트의 프로젝트·작업·스냅샷 일치 검증"""
        task_id, _, _ = parse_attempt(request["attempt"])
        grant = request["mounted_grant"]
        if not isinstance(grant, dict) or set(grant) - {*IDENTITY, "mode", "approved_until"}:
            raise ValueError
        if any(type(grant.get(key)) is not type(self.manifest[key]) or grant[key] != self.manifest[key] for key in IDENTITY):
            raise ValueError
        mode, expires = grant.get("mode"), grant.get("approved_until")
        profile = request["profile"]
        if (
            task_id != self.manifest["task_id"] or request["workspace"] != {
                "workspace_id": self.manifest["workspace_id"], "snapshot_sha": self.manifest["base_sha"],
            } or profile != {"profile_id": "workspace-check", "runtime": "fixture"}
            or request["instruction"] != "poc:workspace-read" or request["permission_profile"] != "read-only"
            or type(request["deadline"]) is not int or request["deadline"] <= time()
            or mode not in ("A", "B", "C")
            or (mode == "A" and (type(expires) is not int or expires < request["deadline"]))
            or (mode != "A" and expires is not None)
        ):
            raise ValueError

    def execute(self, request: object) -> dict:
        """검증된 동일 파일 핸들에서 ZIP 체크섬과 고정 파일 본문 확인"""
        if self.used or not isinstance(request, dict) or set(request) != {
            "attempt", "workspace", "mounted_grant", "profile", "instruction", "permission_profile", "deadline",
        }:
            raise ValueError
        self._authorize(request)
        self.used = True
        self.result = self._read(request)
        return self.result

    def status(self, attempt: dict) -> dict:
        """단일 처리 스레드가 보관한 동일 시도의 결과만 반환"""
        parse_attempt(attempt)
        result = self.result if self.result is not None and self.result["attempt"] == attempt else None
        return attempt_status("fixture", attempt, running=False, result=result)

    def _read(self, request: dict) -> dict:
        """정확히 한 번의 고정 샘플 읽기 결과 준비"""
        result = {"attempt": request["attempt"]}
        try:
            if read_manifest(self.directory) != self.manifest:
                raise ValueError
            with (self.directory / "files.zip").open("rb") as stream:
                if os.fstat(stream.fileno()).st_size > MAX_ARCHIVE_BYTES or (
                    file_digest(stream, "sha256").hexdigest() != self.manifest["content_sha256"]
                ):
                    raise ValueError
                stream.seek(0)
                with ZipFile(stream) as archive, archive.open("workspace.txt") as member:
                    data = member.read(MAX_FIXTURE_BYTES + 1)
            if not data or len(data) > MAX_FIXTURE_BYTES or not data.decode("utf-8").strip():
                raise ValueError
        except (OSError, ValueError, KeyError, BadZipFile, RuntimeError):
            return {**result, "status": "failed", "error_code": "configuration"}
        if time() >= request["deadline"]:
            return {**result, "status": "timed_out", "error_code": "timeout"}
        return {**result, "status": "completed", "summary": data.decode("utf-8").strip()}


def main() -> None:
    """격리 경계 확인 실패 시 루프백 리스너를 기동하지 않음"""
    try:
        require_isolation(WORKSPACE, TOKEN_FILE)
        server = WorkspaceRunner(("127.0.0.1", 8082), TOKEN_FILE.read_text(encoding="ascii").strip(), WORKSPACE)
    except (OSError, ValueError, RecursionError):
        raise SystemExit("작업공간 검증 Runner의 읽기 전용 마운트 및 격리 설정을 확인해 주세요.") from None
    with server:
        server.serve_forever()


if __name__ == "__main__":
    main()
