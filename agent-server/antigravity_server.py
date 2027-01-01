"""Antigravity PoC 모델 조회와 단건 제어를 제공하는 인증된 루프백 Agent Server"""

import argparse
import re
import signal
from hashlib import sha256
from http import HTTPStatus
from http.server import ThreadingHTTPServer
from pathlib import Path
from socket import socket
from threading import Event, Lock
from time import monotonic, time
from uuid import UUID

from adapters import antigravity as agy
from adapters.antigravity_login import CODE_PATTERN, LoginSession
from compose_connection import runner_host
from server import ActiveAttempt, FIXTURE_FILE, SOCKET_TIMEOUT_SECONDS, RunnerRequestHandler, attempt_status, parse_attempt


READINESS_PATH = "/internal/runtime/readiness"
STATUS_PATH = "/internal/runtime/status"
MODELS_PATH = "/internal/runtime/models"
EXECUTE_PATH = "/internal/runtime/execute"
CANCEL_PATH = "/internal/runtime/cancel"
ACCOUNT_PATH = "/internal/runtime/antigravity/account"
TOKEN_FILE = Path("/run/secrets/agent_server_runtime_token")
FIXTURE_ID = "poc-fixture"
FIXTURE_COMMAND = "poc:antigravity-read"
MAX_ATTEMPTS = 3
PROBE_SECONDS = 15


def _options(value: object) -> agy.ModelOptions:
    """클라이언트에서 실행 종류·프로필·모델 설정만 수용"""
    if not isinstance(value, dict) or set(value) - {"profile_id", "runtime", "antigravity"}:
        raise ValueError
    profile = value.get("profile_id")
    if value.get("runtime") != "antigravity_cli" or not isinstance(profile, str) or re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", profile) is None:
        raise ValueError
    return agy.ModelOptions.parse(value.get("antigravity"))


class AntigravityRunner(ThreadingHTTPServer):
    """공급자 호출을 한 건으로 제한하고 취소 요청에는 별도 연결 사용"""

    # 종료 응답 전에 슬롯 정리와 프로세스 종료를 완료
    daemon_threads = False

    def __init__(
        self, address: tuple[str, int], token: str, expected: str, snapshot_sha: str, *,
        confirmed: bool, compose_network: bool = False,
    ) -> None:
        """루프백 주소와 내부 인증 및 고정 샘플로 서비스 초기화"""
        if (not compose_network and address[0] != "127.0.0.1") or re.fullmatch(r"[A-Za-z0-9_-]{32,128}", token) is None:
            raise ValueError("유효한 루프백 주소와 Runner 인증이 필요합니다.")
        self.authorization = f"Bearer {token}"
        self.expected = expected
        self.workspace = {"workspace_id": FIXTURE_ID, "snapshot_sha": snapshot_sha}
        self.confirmed = confirmed
        self.lock = Lock()
        self.active: ActiveAttempt | None = None
        self.login: LoginSession | None = None
        self.attempts: dict[tuple[str, ...], bool] = {}
        self.results: dict[tuple[str, ...], dict] = {}
        self.disabled = False
        self.stopping = Event()
        super().__init__(address, AntigravityRequestHandler)
        self.timeout = 0.2

    def get_request(self) -> tuple[socket, tuple[str, int]]:
        """요청 본문을 끝까지 보내지 않는 내부 연결 시간 제한"""
        connection, address = super().get_request()
        connection.settimeout(SOCKET_TIMEOUT_SECONDS)
        return connection, address

    def readiness(self, options: agy.ModelOptions) -> dict[str, object]:
        """실행과 동시에 전용 인증 홈을 조회하지 않도록 준비 확인 직렬화"""
        with self.lock:
            if self._cli_busy() or len(self.attempts) >= MAX_ATTEMPTS:
                return {"ready": False, "error_code": "configuration"}
            try:
                state = agy.readiness(options, confirmed=self.confirmed, deadline=monotonic() + PROBE_SECONDS,
                                      cancelled=self.stopping)
                if state.get("error_code") == "authentication":
                    self.confirmed = False
                return state
            except agy.AgyError:
                self.disabled = True
                return {"ready": False, "error_code": "configuration"}

    def models(self) -> dict[str, object]:
        """활성 실행과 충돌하지 않는 범위에서 계정의 모델 목록 조회"""
        with self.lock:
            if self._cli_busy():
                return {"models": [], "error_code": "configuration"}
            try:
                catalog = agy.model_catalog(confirmed=self.confirmed, deadline=monotonic() + PROBE_SECONDS,
                                            cancelled=self.stopping)
                if catalog.get("error_code") == "authentication":
                    self.confirmed = False
                return catalog
            except agy.AgyError:
                self.disabled = True
                return {"models": [], "error_code": "configuration"}

    def account_status(self) -> str:
        """공식 로그인 상태를 읽고 작업 중이거나 확인 실패 시 미확인 반환"""
        with self.lock:
            if self._cli_busy():
                return "unknown"
            try:
                code = agy.login_status(monotonic() + 3, self.stopping)
                # 로그아웃을 관측한 서버에서 이전 계정의 수동 플랜 확인 재사용 방지
                if code == 1:
                    self.confirmed = False
                return {0: "authenticated", 1: "login_required"}.get(code, "unknown")
            except agy.AgyError as error:
                if error.code == "cleanup_failed":
                    self.disabled = True
            except OSError:
                pass
            return "unknown"

    def _cli_busy(self) -> bool:
        """호출자가 잠근 상태에서 로그인 또는 실행이 전용 홈을 점유하는지 확인"""
        if self.login is not None:
            if not self.login.finished.is_set():
                return True
            self.disabled |= self.login.cleanup_failed
        return self.stopping.is_set() or self.active is not None or self.disabled

    def login_request(self, action: str, login_id: str | None, code: str | None) -> dict[str, str]:
        """동일 실행기에서 로그인 시작과 ID가 일치하는 후속 요청 처리"""
        if not self.lock.acquire(timeout=0.25):
            return {"state": "busy"}
        try:
            if action == "start":
                if self.login is not None and not self.login.finished.is_set():
                    return self.login.status(include_link=True)
                if self._cli_busy():
                    return {"state": "busy"}
                # 계정 변경을 시도한 이후 기존 유료 플랜 수동 확인 재사용 방지
                self.confirmed = False
                self.login = LoginSession()
            elif self.login is None or self.login.id != login_id:
                return {"state": "expired"}
            elif action == "cancel" and not self.login.finished.is_set():
                self.login.cancelled.set()
            elif action == "submit" and code is not None:
                if not self.login.submit(code) and not self.login.finished.is_set():
                    return {"state": "busy"}
            return self.login.status(include_link=action in ("start", "status"))
        finally:
            self.lock.release()

    def execute(self, request: dict[str, object], options: agy.ModelOptions) -> dict[str, object]:
        """확정된 샘플을 한 번 읽고 동일 시도에 정규화한 결과 반환"""
        identity = parse_attempt(request["attempt"])
        response = {"attempt": request["attempt"]}
        remaining = request["deadline"] - time()
        if remaining <= 0:
            return {**response, "status": "timed_out", "error_code": "timeout"}
        with self.lock:
            if (
                self._cli_busy() or identity in self.attempts or len(self.attempts) >= MAX_ATTEMPTS
            ):
                return {**response, "status": "failed", "error_code": "configuration"}
            attempt = self.active = ActiveAttempt(identity)
            self.attempts[identity] = False

        cleaned = False
        try:
            outcome, cleaned = self._run_attempt(options, monotonic() + min(remaining, agy.RUN_SECONDS), attempt)
        finally:
            with self.lock:
                if cleaned:
                    if outcome["status"] == "completed" and attempt.cancelled.is_set():
                        outcome = {"status": "cancelled"}
                    self.results[identity] = {**response, **outcome}
                self.attempts[identity] = cleaned
                self.disabled |= not cleaned
                self.active = None
                attempt.finished.set()
        return {**response, **outcome}

    def _run_attempt(self, options: agy.ModelOptions, deadline: float, attempt: ActiveAttempt) -> tuple[dict, bool]:
        """공급자 실행의 정규화 결과와 프로세스 정리 확인 여부 반환"""
        try:
            # 상태 조회 이후 취소·구독 상태 변경을 반영하도록 실제 실행 직전 재확인
            state = agy.readiness(options, confirmed=self.confirmed, deadline=min(deadline, monotonic() + PROBE_SECONDS),
                                  cancelled=attempt.cancelled)
            if attempt.cancelled.is_set():
                return {"status": "cancelled"}, True
            if not state["ready"]:
                error = state.get("error_code", "configuration")
                if error == "authentication":
                    with self.lock:
                        self.confirmed = False
                status = "timed_out" if error == "timeout" else "failed"
                return {"status": status, "error_code": error, "quota_reset_at": state.get("quota_reset_at")}, True
            agy.execute(options, self.expected, deadline, attempt.cancelled)
            if attempt.cancelled.is_set():
                return {"status": "cancelled"}, True
            return {"status": "completed", "summary": self.expected}, True
        except agy.AgyError as error:
            if error.code == "cancelled":
                return {"status": "cancelled"}, True
            cleaned = error.code != "cleanup_failed"
            code = error.code if cleaned else "execution_failed"
            return {"status": "timed_out" if code == "timeout" else "failed", "error_code": code}, cleaned
        except OSError:
            return {"status": "failed", "error_code": "execution_failed"}, True

    def status(self, attempt: dict) -> dict:
        """같은 시도의 진행 여부와 정리가 확인된 종료 결과만 조회"""
        identity = parse_attempt(attempt)
        with self.lock:
            return attempt_status("antigravity_cli", attempt, running=self.active is not None and self.active.identity == identity,
                                  result=self.results.get(identity))

    def cancel(self, identity: tuple[str, ...]) -> bool:
        """다른 작업에는 영향을 주지 않고 해당 실행의 정리를 확인"""
        with self.lock:
            active = self.active
            if active is None or active.identity != identity:
                return self.attempts.get(identity, False)
            active.cancelled.set()
        if not active.finished.wait(timeout=2.5):
            return False
        with self.lock:
            return self.attempts[identity]


class AntigravityRequestHandler(RunnerRequestHandler):
    """공통 HTTP 인증 이후 고정 PoC 입력과 명시적 시도만 분배"""

    server: AntigravityRunner
    request_paths = (STATUS_PATH, READINESS_PATH, MODELS_PATH, EXECUTE_PATH, CANCEL_PATH, ACCOUNT_PATH)
    max_request_bytes = 4096

    def _dispatch(self, request: object) -> None:
        """경로별 승인된 형태만 받아 실행기에 전달"""
        try:
            if self.path == ACCOUNT_PATH:
                result = self._account(request)
            elif self.path == STATUS_PATH and isinstance(request, dict) and set(request) == {"attempt"}:
                result = self.server.status(request["attempt"])
            elif self.path == STATUS_PATH:
                if request != {} and (
                    not isinstance(request, dict) or set(request) != {"check_account"} or request["check_account"] is not False
                ):
                    raise ValueError
                result = {"runtime": "antigravity_cli", "account_status": self.server.account_status() if request == {} else "unknown"}
            elif self.path == CANCEL_PATH:
                result = {"stopped": self.server.cancel(parse_attempt(request))}
            elif self.path == READINESS_PATH:
                result = self.server.readiness(_options(request))
            elif self.path == MODELS_PATH:
                if request != {}:
                    raise ValueError
                result = self.server.models()
            else:
                if (
                    not isinstance(request, dict) or set(request) != {"attempt", "profile", "instruction", "permission_profile", "deadline", "workspace"}
                    or request["workspace"] != self.server.workspace or request["instruction"] != FIXTURE_COMMAND
                    or request["permission_profile"] != "read-only" or type(request["deadline"]) is not int
                    or not 0 < request["deadline"] <= 253402300799
                ):
                    raise ValueError
                result = self.server.execute(request, _options(request["profile"]))
        except ValueError:
            self._respond(HTTPStatus.UNPROCESSABLE_CONTENT, {"error": "unsupported_request"})
            return
        except agy.AgyError as error:
            result = {"ready": False, "error_code": error.code}
            if self.path == EXECUTE_PATH:
                try:
                    parse_attempt(request["attempt"])
                except ValueError:
                    self._respond(HTTPStatus.UNPROCESSABLE_CONTENT, {"error": "unsupported_request"})
                    return
                result = {"attempt": request["attempt"], "status": "failed", "error_code": error.code}
        self._respond(HTTPStatus.OK, result)

    def _account(self, request: object) -> dict[str, str]:
        """공식 로그인 조작의 인자만 수용하고 승인 코드 원문은 응답에서 제외"""
        if not isinstance(request, dict):
            raise ValueError
        action = request.get("action")
        if action == "start" and set(request) == {"action"}:
            return self.server.login_request(action, None, None)
        login_id = request.get("login_id")
        if not isinstance(login_id, str) or str(UUID(login_id)) != login_id:
            raise ValueError
        if action in ("status", "cancel") and set(request) == {"action", "login_id"}:
            return self.server.login_request(action, login_id, None)
        code = request.get("code")
        if action == "submit" and set(request) == {"action", "login_id", "code"} and isinstance(code, str) and CODE_PATTERN.fullmatch(code):
            return self.server.login_request(action, login_id, code)
        raise ValueError


def main() -> None:
    """전용 환경과 계정 소유자 확인 옵션으로 루프백 서버 시작"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-subscription-only", action="store_true")
    parser.add_argument("--compose-network", action="store_true")
    args = parser.parse_args()
    try:
        expected = agy.check_isolation()
        snapshot_sha = sha256(FIXTURE_FILE.read_bytes()).hexdigest()
        token = TOKEN_FILE.read_text(encoding="ascii").strip()
        host = runner_host("pao-antigravity-internal", compose_network=args.compose_network)
        server = AntigravityRunner((host, 8080), token, expected, snapshot_sha,
                                    confirmed=args.confirm_subscription_only, compose_network=args.compose_network)
    except (OSError, ValueError, agy.AgyError):
        raise SystemExit("Antigravity PoC의 Linux 격리, 샘플 및 내부 토큰 설정을 확인해 주세요.") from None
    for stop_signal in (signal.SIGINT, signal.SIGTERM):
        signal.signal(stop_signal, lambda *_: server.stopping.set())
    with server:
        while not server.stopping.is_set():
            server.handle_request()
        with server.lock:
            if server.active is not None:
                server.active.cancelled.set()
            login = server.login
            if login is not None:
                login.cancelled.set()
        if login is not None and (not login.finished.wait(timeout=5) or login.cleanup_failed):
            raise SystemExit("Antigravity 공식 로그인 프로세스 종료를 확인하지 못했습니다.")


if __name__ == "__main__":
    main()
