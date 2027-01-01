"""외부 리디렉션 없이 고정된 내부 Runner에 제한된 JSON 전달"""

import json
import re
from contextlib import closing
from dataclasses import dataclass, field
from http import HTTPStatus
from http.client import HTTPConnection, HTTPException
from typing import ClassVar

from pydantic import ValidationError

from app.modules.runtimes.contracts import RunnerAttemptStatus, RuntimeAttempt, RuntimeErrorCode, RuntimeKind


MAX_RESPONSE_BYTES = 32 * 1024
RESPONSE_ERRORS: dict[int, RuntimeErrorCode] = {
    HTTPStatus.UNAUTHORIZED: "authentication",
    HTTPStatus.FORBIDDEN: "permission_denied",
    HTTPStatus.BAD_REQUEST: "invalid_request",
    HTTPStatus.UNPROCESSABLE_CONTENT: "invalid_request",
}


class RunnerRequestError(RuntimeError):
    """Runner의 요청 실패를 원문 없는 작업 오류 코드로 제공"""

    def __init__(self, code: RuntimeErrorCode, *, quota_reset_at: int | None = None) -> None:
        """내부 토큰, 요청 본문 및 응답 원문을 제외한 오류 코드 보관"""
        super().__init__(code)
        self.code = code
        self.quota_reset_at = quota_reset_at


@dataclass(frozen=True)
class LoopbackRunner:
    """기본 루프백과 하위 클라이언트가 명시한 주소만 사용하는 내부 HTTP 전송"""

    _allowed_endpoints: ClassVar[frozenset[tuple[str, int]]] = frozenset()
    token: str = field(repr=False)
    port: int
    host: str = "127.0.0.1"

    def __post_init__(self) -> None:
        """작업 실행 전 내부 Bearer 토큰과 신뢰된 주소 확인"""
        if re.fullmatch(r"[A-Za-z0-9_-]{32,128}", self.token) is None:
            raise ValueError("유효한 Agent Server 내부 토큰을 설정해 주세요.")
        if not 1 <= self.port <= 65535:
            raise ValueError("Agent Server 포트는 1~65535 범위여야 합니다.")
        if self.host != "127.0.0.1" and (self.host, self.port) not in self._allowed_endpoints:
            raise ValueError("Agent Server 내부 주소를 확인해 주세요.")

    def read_attempt_status(
        self, path: str, attempt: RuntimeAttempt, runtime: RuntimeKind, *, timeout: float,
    ) -> RunnerAttemptStatus:
        """인증된 상태 응답이 요청한 런타임과 시도를 가리키는지 검증"""
        response = self.post(path, {"attempt": attempt.model_dump()}, timeout=timeout)
        try:
            status = RunnerAttemptStatus.model_validate(response)
        except ValidationError:
            raise RunnerRequestError("invalid_response") from None
        if (status.runtime, status.attempt) != (runtime, attempt):
            raise RunnerRequestError("invalid_response")
        return status

    def post(self, path: str, payload: dict[str, object], *, timeout: float) -> object:
        """인증된 JSON 요청을 한 번 보내고 제한된 응답 본문만 읽어 반환"""
        try:
            with closing(HTTPConnection(self.host, self.port, timeout=timeout)) as client:
                client.request("POST", path, body=json.dumps(payload), headers={
                    "Authorization": f"Bearer {self.token}",
                    "Content-Type": "application/json",
                })
                response = client.getresponse()
                if response.status != HTTPStatus.OK:
                    raise RunnerRequestError(RESPONSE_ERRORS.get(response.status, "upstream"))
                if response.headers.get_content_type() != "application/json":
                    raise RunnerRequestError("invalid_response")
                body = response.read(MAX_RESPONSE_BYTES + 1)
        except TimeoutError:
            raise RunnerRequestError("timeout") from None
        except OSError:
            raise RunnerRequestError("connection") from None
        except HTTPException:
            raise RunnerRequestError("invalid_response") from None

        if len(body) > MAX_RESPONSE_BYTES:
            raise RunnerRequestError("invalid_response")
        try:
            return json.loads(body.decode("utf-8"))
        except (ValueError, RecursionError):
            raise RunnerRequestError("invalid_response") from None
