"""Codex 공식 계정 제어와 무과금 읽기 샘플을 제공하는 루프백 실행기"""

import argparse
import os
import re
import signal
import sys
from hashlib import sha256
from http import HTTPStatus
from http.server import ThreadingHTTPServer
from pathlib import Path
from socket import socket
from tempfile import TemporaryDirectory
from threading import Event, Lock
from time import time
from uuid import UUID

from adapters.codex import CODEX_HOME
from adapters.codex_app_server import AppServerError, CodexAccount
from compose_connection import codex_callback_relays, runner_host
from server import ActiveAttempt, FIXTURE_FILE, SOCKET_TIMEOUT_SECONDS, RunnerRequestHandler, attempt_status, parse_attempt, read_fixture_bytes


RUNTIME_PATH = "/internal/runtime/"
RUNTIME = "codex_cli"
FIXTURE_COMMAND = "poc:codex-read"
TOKEN_FILE = Path("/run/secrets/agent_server_runtime_token")
MAX_ATTEMPTS = 3


def validate_profile(profile: object) -> None:
    """Codex 공급자의 기존 읽기 프로필 식별자만 허용"""
    if (
        not isinstance(profile, dict) or set(profile) != {"runtime", "profile_id"} or profile["runtime"] != RUNTIME
        or not isinstance(profile["profile_id"], str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", profile["profile_id"])
    ):
        raise ValueError


class CodexRunner(ThreadingHTTPServer):
    """계정 제어를 직렬화하고 고정 샘플 읽기 시도만 제한적으로 수용"""

    daemon_threads = False

    def __init__(
        self, address: tuple[str, int], token: str, account: CodexAccount, fixture: Path, *, fixture_only: bool = False,
        compose_network: bool = False,
    ) -> None:
        """운영자가 마운트한 고정 샘플의 초기 해시와 내부 인증 구성"""
        if (not compose_network and address[0] != "127.0.0.1") or re.fullmatch(r"[A-Za-z0-9_-]{32,128}", token) is None:
            raise ValueError
        self.authorization = f"Bearer {token}"
        self.account = account
        self.account_lock = Lock()
        self.fixture = fixture
        self.workspace = {"workspace_id": "poc-fixture", "snapshot_sha": sha256(read_fixture_bytes(fixture)).hexdigest()}
        self.fixture_only = fixture_only
        self.run_lock = Lock()
        self.active: ActiveAttempt | None = None
        self.attempts: set[tuple[str, ...]] = set()
        self.results: dict[tuple[str, ...], dict] = {}
        self.stopping = Event()
        super().__init__(address, CodexRequestHandler)
        self.timeout = 0.25

    def get_request(self) -> tuple[socket, tuple[str, int]]:
        """느린 내부 연결에 본문 읽기 시간 제한 적용"""
        connection, address = super().get_request()
        connection.settimeout(SOCKET_TIMEOUT_SECONDS)
        return connection, address

    def account_request(self, action: str, login_id: str | None = None) -> dict[str, str]:
        """갱신 중인 로그인과 충돌할 때 동시 계정 RPC 실행 방지"""
        if self.stopping.is_set() or not self.account_lock.acquire(timeout=0.25):
            return {"state": "busy"}
        try:
            return self.account.request(action, login_id)
        finally:
            self.account_lock.release()

    def models(self) -> dict[str, object]:
        """로그인 또는 로그아웃이 진행되는 세션과 목록 요청을 직렬화"""
        if self.stopping.is_set() or not self.account_lock.acquire(timeout=0.25):
            return {"models": [], "error_code": "configuration"}
        try:
            return self.account.models()
        finally:
            self.account_lock.release()

    def readiness(self) -> dict[str, object]:
        """계정 변경과 직렬화하여 검증된 세션에서만 공식 한도 조회"""
        if self.stopping.is_set() or not self.account_lock.acquire(timeout=0.25):
            return {"ready": False, "error_code": "configuration"}
        try:
            return self.account.readiness()
        finally:
            self.account_lock.release()

    def execute(self, request: object) -> dict[str, object]:
        """모의 검증을 명시한 서버에서만 확정된 샘플을 읽고 동일 시도에 결과 반환"""
        if (
            not isinstance(request, dict)
            or set(request) != {"attempt", "profile", "instruction", "permission_profile", "deadline", "workspace"}
            or request["instruction"] != FIXTURE_COMMAND or request["workspace"] != self.workspace
            or request["permission_profile"] != "read-only"
            or type(request["deadline"]) is not int or not 0 < request["deadline"] <= 253402300799
        ):
            raise ValueError
        validate_profile(request["profile"])
        identity = parse_attempt(request["attempt"])
        response = {"attempt": request["attempt"]}
        if not self.fixture_only:
            return {**response, "status": "failed", "error_code": "credits_not_blocked"}
        if time() >= request["deadline"]:
            return {**response, "status": "timed_out", "error_code": "timeout"}
        with self.run_lock:
            if self.stopping.is_set() or self.active or identity in self.attempts or len(self.attempts) >= MAX_ATTEMPTS:
                return {**response, "status": "failed", "error_code": "configuration"}
            attempt = self.active = ActiveAttempt(identity)
            self.attempts.add(identity)
        try:
            content = read_fixture_bytes(self.fixture)
            if sha256(content).hexdigest() != self.workspace["snapshot_sha"]:
                outcome = {"status": "failed", "error_code": "configuration"}
            else:
                outcome = {"status": "completed", "summary": content.decode("utf-8").strip()}
        except (OSError, ValueError):
            outcome = {"status": "failed", "error_code": "execution_failed"}
        finally:
            with self.run_lock:
                # 취소 결과와 슬롯 해제를 같은 잠금에서 확정하여 완료 응답과의 경쟁 방지
                if attempt.cancelled.is_set() or self.stopping.is_set():
                    outcome = {"status": "cancelled"}
                elif time() >= request["deadline"]:
                    outcome = {"status": "timed_out", "error_code": "timeout"}
                self.results[identity] = {**response, **outcome}
                self.active = None
                attempt.finished.set()
        return {**response, **outcome}

    def status(self, attempt: dict) -> dict:
        """같은 시도의 결과를 조회하며 계정 RPC나 모델 실행을 시작하지 않음"""
        identity = parse_attempt(attempt)
        with self.run_lock:
            return attempt_status(RUNTIME, attempt, running=self.active is not None and self.active.identity == identity,
                                  result=self.results.get(identity))

    def cancel(self, identity: tuple[str, ...]) -> bool:
        """동일 시도만 취소하고 읽기 슬롯 정리 확인"""
        with self.run_lock:
            active = self.active
            if active is None or active.identity != identity:
                return identity in self.attempts
            active.cancelled.set()
        return active.finished.wait(timeout=2.5)


class CodexRequestHandler(RunnerRequestHandler):
    """인증된 공통 실행 요청과 지정된 Codex 계정 조작만 분배"""

    server: CodexRunner
    request_paths = tuple(RUNTIME_PATH + path for path in ("status", "readiness", "execute", "cancel", "models", "codex/account"))
    max_request_bytes = 4096

    def _dispatch(self, request: object) -> None:
        """시도 검증 및 비용 차단을 로그인 성공 여부와 독립 적용"""
        path = self.path.removeprefix(RUNTIME_PATH)
        try:
            if path == "codex/account":
                result = self._account(request)
            elif path == "models":
                if request != {}:
                    raise ValueError
                result = self.server.models()
            elif path == "status" and isinstance(request, dict) and set(request) == {"attempt"}:
                result = self.server.status(request["attempt"])
            elif path == "status":
                if request == {}:
                    state = self.server.account_request("status")["state"]
                elif isinstance(request, dict) and set(request) == {"check_account"} and request["check_account"] is False:
                    state = "unknown"
                else:
                    raise ValueError
                account_status = state if state in ("authenticated", "login_required") else "unknown"
                if state == "plan_unconfirmed":
                    account_status = "authenticated"
                result = {"runtime": RUNTIME, "account_status": account_status}
            elif path == "readiness":
                validate_profile(request)
                result = self.server.readiness()
            elif path == "cancel":
                result = {"stopped": self.server.cancel(parse_attempt(request))}
            else:
                result = self.server.execute(request)
        except ValueError:
            self._respond(HTTPStatus.UNPROCESSABLE_CONTENT, {"error": "unsupported_request"})
            return
        self._respond(HTTPStatus.OK, result)

    def _account(self, request: object) -> dict[str, str]:
        """정해진 계정 조작만 받고 취소는 대기 중인 로그인 ID로 제한"""
        if not isinstance(request, dict) or request.get("action") not in ("status", "start", "cancel", "logout"):
            raise ValueError
        action = request["action"]
        if action == "cancel":
            login_id = request.get("login_id")
            if set(request) != {"action", "login_id"} or not isinstance(login_id, str) or str(UUID(login_id)) != login_id:
                raise ValueError
            return self.server.account_request(action, login_id)
        if set(request) != {"action"}:
            raise ValueError
        return self.server.account_request(action)


def main() -> None:
    """비루트 읽기 전용 환경과 전용 홈을 확인한 뒤 서버 시작"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture-only", action="store_true")
    parser.add_argument("--compose-network", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="codex-runner-", dir="/tmp") as scratch:
        try:
            if (
                sys.platform != "linux" or os.geteuid() == 0
                or not all(os.statvfs(path).f_flag & os.ST_RDONLY for path in (Path("/"), FIXTURE_FILE.parent))
                or not CODEX_HOME.is_dir() or CODEX_HOME.is_symlink() or CODEX_HOME.stat().st_uid != os.geteuid()
                or CODEX_HOME.stat().st_mode & 0o077 or (CODEX_HOME / "config.toml").exists()
                or (CODEX_HOME / "auth.json").is_symlink()
            ):
                raise ValueError
            token = TOKEN_FILE.read_text(encoding="ascii").strip()
            account = CodexAccount(Path(scratch))
            host = runner_host("pao-codex-internal", compose_network=args.compose_network)
            server = CodexRunner((host, 8081), token, account, FIXTURE_FILE, fixture_only=args.fixture_only,
                                 compose_network=args.compose_network)
        except (OSError, ValueError):
            raise SystemExit("Codex 실행기의 Linux 격리, 전용 홈 및 내부 토큰 설정을 확인해 주세요.") from None
        for stop_signal in (signal.SIGINT, signal.SIGTERM):
            signal.signal(stop_signal, lambda *_: server.stopping.set())
        with server, codex_callback_relays(enabled=args.compose_network):
            while not server.stopping.is_set():
                server.handle_request()
                if server.account_lock.acquire(blocking=False):
                    try:
                        account.tick()
                    finally:
                        server.account_lock.release()
        try:
            account.close()
        except AppServerError:
            raise SystemExit("Codex App Server 종료를 확인하지 못했습니다.") from None


if __name__ == "__main__":
    main()
