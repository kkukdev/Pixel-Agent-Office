"""고정 Runner의 내부 요청 인증, JSON 검증 및 작업 공간 결과 회귀 검사"""

import json
import unittest
from http import HTTPStatus
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread

from server import MAX_REQUEST_BYTES, RUN_PATH, RUN_REQUEST, FixtureRunner


FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "workspace.txt"
TEST_TOKEN = "a" * 32


class FixtureRunnerTests(unittest.TestCase):
    """루프백 임시 포트에서 실제 HTTP 요청으로 Runner 경계 검증"""

    def setUp(self) -> None:
        """테스트별 임시 포트 기동 및 종료 등록"""
        server = FixtureRunner(("127.0.0.1", 0), TEST_TOKEN, FIXTURE)
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.port = server.server_port

    def _post(
        self,
        body: bytes,
        *,
        token: str | None = TEST_TOKEN,
        path: str = RUN_PATH,
        content_type: str = "application/json",
    ) -> tuple[int, dict[str, str]]:
        """인증과 본문을 지정해 POST 응답 상태 및 JSON 반환"""
        headers = {"Content-Type": content_type}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        connection = HTTPConnection("127.0.0.1", self.port, timeout=3)
        try:
            connection.request("POST", path, body=body, headers=headers)
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def test_valid_request_reads_fixture(self) -> None:
        """정상 요청에 마운트 대상을 읽어 반환하고 샘플 내용 보존"""
        expected = FIXTURE.read_text(encoding="utf-8")
        status, result = self._post(json.dumps(RUN_REQUEST).encode())

        self.assertEqual(status, HTTPStatus.OK)
        self.assertEqual(result, {"status": "completed", "summary": expected.strip()})
        self.assertEqual(FIXTURE.read_text(encoding="utf-8"), expected)

    def test_denies_missing_and_wrong_tokens(self) -> None:
        """토큰 누락과 불일치 요청에서 샘플에 접근하지 못하도록 차단"""
        for token in (None, "b" * 32):
            with self.subTest(token=token):
                status, result = self._post(json.dumps(RUN_REQUEST).encode(), token=token)
                self.assertEqual(status, HTTPStatus.UNAUTHORIZED)
                self.assertEqual(result, {"error": "unauthorized"})

    def test_denies_unknown_workspace_and_permissions(self) -> None:
        """허용하지 않은 작업 공간, 요청 필드 및 쓰기 프로필 차단"""
        cases = (
            {**RUN_REQUEST, "workspace_id": "other-workspace"},
            {**RUN_REQUEST, "runtime_profile": "other-runtime"},
            {**RUN_REQUEST, "permission_profile": "workspace-write"},
            {**RUN_REQUEST, "path": "other-file.txt"},
        )
        for request in cases:
            with self.subTest(request=request):
                status, result = self._post(json.dumps(request).encode())
                self.assertEqual(status, HTTPStatus.UNPROCESSABLE_CONTENT)
                self.assertEqual(result, {"error": "unsupported_request"})

    def test_denies_invalid_request_format(self) -> None:
        """잘못된 JSON 및 본문 형식 처리"""
        self.assertEqual(self._post(b"{")[0], HTTPStatus.BAD_REQUEST)
        self.assertEqual(self._post(b"{}", content_type="text/plain")[0], HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
        self.assertEqual(self._post(b"{}", path="/other")[0], HTTPStatus.NOT_FOUND)

    def test_denies_excessive_body(self) -> None:
        """본문을 받기 전에 허용 크기를 초과한 요청 차단"""
        status, result = self._post(b" " * (MAX_REQUEST_BYTES + 1))
        self.assertEqual(status, HTTPStatus.CONTENT_TOO_LARGE)
        self.assertEqual(result, {"error": "request_too_large"})


class FixtureRunnerStartupTests(unittest.TestCase):
    """인증 파일과 작업 공간의 기동 선행 조건 검사"""

    def test_requires_token_and_fixture(self) -> None:
        """필수 토큰 및 샘플이 없을 때 소켓을 열기 전 오류 발생"""
        with self.assertRaisesRegex(ValueError, "토큰"):
            FixtureRunner(("127.0.0.1", 0), "", FIXTURE)
        with self.assertRaisesRegex(ValueError, "샘플"):
            FixtureRunner(("127.0.0.1", 0), TEST_TOKEN, FIXTURE.with_name("missing.txt"))
