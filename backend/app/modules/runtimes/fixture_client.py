"""루프백 Agent Server의 읽기 전용 샘플 호출과 응답 검증 모듈"""

import json
import re
from contextlib import closing
from dataclasses import dataclass, field
from http import HTTPStatus
from http.client import HTTPConnection, HTTPException


FIXTURE_PROFILE = "fixture-read"
FIXTURE_PORT = 8080
FIXTURE_TIMEOUT_SECONDS = 5
MAX_RESPONSE_BYTES = 32 * 1024
FIXTURE_REQUEST = {
    "runtime_profile": FIXTURE_PROFILE,
    "workspace_id": "poc-fixture",
    "permission_profile": "read-only",
}
RESPONSE_ERRORS = {
    HTTPStatus.UNAUTHORIZED: "authentication",
    HTTPStatus.FORBIDDEN: "permission_denied",
    HTTPStatus.BAD_REQUEST: "invalid_request",
    HTTPStatus.UNPROCESSABLE_CONTENT: "invalid_request",
}


class FixtureRunnerError(RuntimeError):
    """기존 작업 오류 코드로 반영할 샘플 실행 실패"""

    def __init__(self, code: str) -> None:
        """인증 헤더와 응답 원문을 제외한 오류 코드 보관"""
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class FixtureRunnerClient:
    """테스트 네임스페이스 내부 Agent Server 접속 설정"""

    token: str = field(repr=False)
    port: int = FIXTURE_PORT

    def __post_init__(self) -> None:
        """작업 점유 전에 내부 Bearer 토큰과 포트 범위 확인"""
        if re.fullmatch(r"[A-Za-z0-9_-]{32,128}", self.token) is None:
            raise ValueError("AGENT_SERVER_POC_TOKEN에 유효한 테스트 토큰을 설정해 주세요.")
        if not 1 <= self.port <= 65535:
            raise ValueError("Agent Server 테스트 포트는 1~65535 범위여야 합니다.")

    def read_fixture(self) -> str:
        """인증된 고정 샘플 요청 한 번의 요약만 반환"""
        # 작업 ID·Lease·프롬프트는 워커에 유지하고 고정 샘플 프로필만 전달
        try:
            with closing(HTTPConnection("127.0.0.1", self.port, timeout=FIXTURE_TIMEOUT_SECONDS)) as client:
                client.request("POST", "/internal/runs", body=json.dumps(FIXTURE_REQUEST), headers={
                    "Authorization": f"Bearer {self.token}",
                    "Content-Type": "application/json",
                })
                response = client.getresponse()
                if response.status != HTTPStatus.OK:
                    raise FixtureRunnerError(RESPONSE_ERRORS.get(response.status, "upstream"))
                if response.headers.get_content_type() != "application/json":
                    raise FixtureRunnerError("invalid_response")
                body = response.read(MAX_RESPONSE_BYTES + 1)
        except TimeoutError:
            raise FixtureRunnerError("timeout") from None
        except OSError:
            raise FixtureRunnerError("connection") from None
        except HTTPException:
            raise FixtureRunnerError("invalid_response") from None

        if len(body) > MAX_RESPONSE_BYTES:
            raise FixtureRunnerError("invalid_response")
        try:
            record = json.loads(body.decode("utf-8"))
        except (ValueError, RecursionError):
            raise FixtureRunnerError("invalid_response") from None
        if not isinstance(record, dict) or record.get("status") != "completed":
            raise FixtureRunnerError("invalid_response")
        summary = record.get("summary")
        # JSON에서 복원된 단독 surrogate와 텍스트 줄바꿈 외 제어 문자는 저장 전에 차단
        if not isinstance(summary, str) or not summary.strip() or not summary.replace("\n", "").isprintable():
            raise FixtureRunnerError("invalid_response")
        return summary
