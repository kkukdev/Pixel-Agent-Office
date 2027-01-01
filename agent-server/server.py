"""격리된 PoC의 내부 인증 및 고정 작업 공간 읽기 검증 서버"""

import json
import re
from dataclasses import dataclass, field
from hmac import compare_digest
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from socket import socket
from threading import Event


RUN_PATH = "/internal/runs"
RUN_REQUEST = {
    "runtime_profile": "fixture-read",
    "workspace_id": "poc-fixture",
    "permission_profile": "read-only",
}
MAX_REQUEST_BYTES = 1024
MAX_FIXTURE_BYTES = 4096
SOCKET_TIMEOUT_SECONDS = 5.0
TOKEN_FILE = Path("/run/secrets/agent_server_poc_token")
FIXTURE_FILE = Path("/workspace/workspace.txt")
ATTEMPT_FIELDS = ("task_id", "run_id", "attempt_id")


def parse_attempt(value: object) -> tuple[str, ...]:
    """구독 실행기의 공통 시도 식별자 세 개를 UUID 형식으로 검증"""
    if not isinstance(value, dict) or set(value) != set(ATTEMPT_FIELDS):
        raise ValueError
    ids = tuple(value[name] for name in ATTEMPT_FIELDS)
    if any(not isinstance(item, str) or re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", item) is None for item in ids):
        raise ValueError
    return ids


@dataclass
class ActiveAttempt:
    """별도 HTTP 요청에서 같은 시도의 취소 요청과 종료 확인에 사용하는 상태"""

    identity: tuple[str, ...]
    cancelled: Event = field(default_factory=Event)
    finished: Event = field(default_factory=Event)


def attempt_status(runtime: str, attempt: dict, *, running: bool, result: dict | None) -> dict:
    """동일 시도의 진행 여부와 메모리에 남은 종료 결과만 상태로 반환"""
    if result is not None:
        return {"runtime": runtime, "attempt": attempt, "state": "finished", "result": result}
    return {"runtime": runtime, "attempt": attempt, "state": "running" if running else "unknown"}


def read_fixture_bytes(fixture: Path) -> bytes:
    """고정 샘플 경로와 크기를 검증하고 해시 비교에 사용하는 바이트 반환"""
    if fixture.is_symlink() or not fixture.is_file():
        raise ValueError("Runner 작업 공간에 샘플 파일이 없습니다.")
    with fixture.open("rb") as source:
        content = source.read(MAX_FIXTURE_BYTES + 1)
    if not content or len(content) > MAX_FIXTURE_BYTES:
        raise ValueError("Runner 샘플 크기가 허용 범위를 벗어났습니다.")
    return content


def read_fixture(fixture: Path) -> str:
    """고정 샘플의 UTF-8 본문 반환"""
    return read_fixture_bytes(fixture).decode("utf-8").strip()


class RunnerRequestHandler(BaseHTTPRequestHandler):
    """내부 요청의 Bearer 인증, 고정 작업 검증 및 결과 응답"""

    server: "FixtureRunner"
    request_paths = (RUN_PATH,)
    max_request_bytes = MAX_REQUEST_BYTES

    def do_POST(self) -> None:
        """인증된 읽기 전용 테스트 요청에 작업 공간의 고정 결과 반환"""
        authorization = self.headers.get_all("Authorization", [])
        if (
            len(authorization) != 1
            or not authorization[0].isascii()
            or not compare_digest(authorization[0], self.server.authorization)
        ):
            self._respond(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
            return

        if self.path not in self.request_paths:
            self._respond(HTTPStatus.NOT_FOUND, {"error": "not_found"})
            return
        if self.headers.get_content_type() != "application/json":
            self._respond(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"error": "json_required"})
            return

        lengths = self.headers.get_all("Content-Length", [])
        if self.headers.get("Transfer-Encoding") is not None or len(lengths) != 1 or not lengths[0].isdecimal():
            self._respond(HTTPStatus.BAD_REQUEST, {"error": "invalid_content_length"})
            return
        length = lengths[0]
        if len(length) > len(str(self.max_request_bytes)) or int(length) > self.max_request_bytes:
            self._respond(HTTPStatus.CONTENT_TOO_LARGE, {"error": "request_too_large"})
            return

        content_length = int(length)
        # 크기가 제한된 JSON만 읽고 파일 경로나 임의 명령이 포함된 요청 차단
        body = self.rfile.read(content_length)
        if len(body) != content_length:
            self._respond(HTTPStatus.BAD_REQUEST, {"error": "incomplete_body"})
            return
        try:
            request = json.loads(body.decode("utf-8"))
        except (ValueError, RecursionError):
            self._respond(HTTPStatus.BAD_REQUEST, {"error": "invalid_json"})
            return
        self._dispatch(request)

    def _dispatch(self, request: object) -> None:
        """고정 샘플 요청과 일치하면 읽기 결과 반환"""
        if request != RUN_REQUEST:
            self._respond(HTTPStatus.UNPROCESSABLE_CONTENT, {"error": "unsupported_request"})
            return

        self._respond(HTTPStatus.OK, {"status": "completed", "summary": self.server.summary})

    def _respond(self, status: HTTPStatus, payload: dict[str, object]) -> None:
        """길이를 명시한 UTF-8 JSON 응답 전송"""
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if status == HTTPStatus.UNAUTHORIZED:
            self.send_header("WWW-Authenticate", "Bearer")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        """요청 경로와 메시지 원문이 기본 HTTP 로그에 기록되는 현상 방지"""


class FixtureRunner(HTTPServer):
    """단일 요청 처리와 한 곳으로 고정된 읽기 대상 제공"""

    def __init__(self, address: tuple[str, int], token: str, fixture: Path) -> None:
        """토큰과 샘플을 검증해 소켓을 열기 전에 잘못된 마운트 차단"""
        if re.fullmatch(r"[A-Za-z0-9_-]{32,128}", token) is None:
            raise ValueError("Runner 내부 인증 토큰의 형식이 올바르지 않습니다.")

        self.authorization = f"Bearer {token}"
        self.summary = read_fixture(fixture)
        super().__init__(address, RunnerRequestHandler)

    def get_request(self) -> tuple[socket, tuple[str, int]]:
        """읽기를 멈춘 연결이 단일 실행 슬롯을 계속 차지하지 않도록 제한"""
        connection, address = super().get_request()
        connection.settimeout(SOCKET_TIMEOUT_SECONDS)
        return connection, address


def main() -> None:
    """마운트된 인증 파일과 샘플로 PoC 내부 서비스 기동"""
    try:
        token = TOKEN_FILE.read_text(encoding="ascii").strip()
        server = FixtureRunner(("127.0.0.1", 8080), token, FIXTURE_FILE)
    except (OSError, ValueError):
        raise SystemExit("Runner 설정을 확인해 주세요. 내부 토큰, 샘플 마운트 또는 수신 주소 오류입니다.") from None

    with server:
        server.serve_forever()


if __name__ == "__main__":
    main()
