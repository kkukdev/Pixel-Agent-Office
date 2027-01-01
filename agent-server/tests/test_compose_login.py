"""Docker 없이 공식 로그인 세션과 루프백 콜백 전달 경계 검증"""

import socket
import sys
import tempfile
import unittest
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Event, Thread
from time import monotonic, sleep
from unittest.mock import Mock, patch

from adapters import antigravity_login as login
from antigravity_server import AntigravityRunner
from compose_connection import CallbackRelay, runner_host


URL = "https://accounts.google.com/o/oauth2/v2/auth?client_id=fixture"


class ComposeLoginTests(unittest.TestCase):
    """인증 공급자 호출 없이 Compose 로그인 제어와 전달 검증"""

    def test_callback_reaches_local_upstream(self) -> None:
        """브라우저의 선행 연결을 두고도 GET과 공식 서버 응답을 지연 없이 전달"""
        class Callback(BaseHTTPRequestHandler):
            """민감정보 없이 임시 브라우저 콜백에 응답"""

            def do_GET(self) -> None:
                """콜백 경로와 응답 전달 확인"""
                self.send_response(200 if self.path == "/auth/callback?state=fixture" else 404)
                self.end_headers()
                self.wfile.write(b"callback-verified")

            def log_message(self, format: str, *args: object) -> None:
                """콜백 원문 로그 생략"""

        with HTTPServer(("127.0.0.1", 0), Callback) as upstream:
            with CallbackRelay(("127.0.0.1", 0), upstream.server_port) as relay:
                worker = Thread(target=upstream.handle_request, daemon=True)
                forward = Thread(target=relay.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
                upstream.timeout = 2
                worker.start()
                forward.start()
                client = HTTPConnection("127.0.0.1", relay.server_address[1], timeout=2)
                try:
                    with socket.create_connection(relay.server_address, timeout=2):
                        client.request("GET", "/auth/callback?state=fixture")
                        response = client.getresponse()
                        self.assertEqual((response.status, response.read()), (200, b"callback-verified"))
                finally:
                    client.close()
                    relay.shutdown()
                    worker.join(timeout=2)
                    forward.join(timeout=2)

    def test_compose_listener_address_is_private(self) -> None:
        """개발 루프백 유지와 Compose 실행기의 private 바인딩 확인"""
        self.assertEqual(runner_host("unused", compose_network=False), "127.0.0.1")
        with patch.object(socket, "gethostbyname", return_value="172.20.0.4"):
            self.assertEqual(runner_host("pao-codex-internal", compose_network=True), "172.20.0.4")
        with patch.object(socket, "gethostbyname", return_value="8.8.8.8"), self.assertRaises(ValueError):
            runner_host("pao-codex-internal", compose_network=True)

    def test_google_url_selection(self) -> None:
        """CLI의 공식 HTTPS 링크만 허용하고 유사 출처와 처리 중 조각 거절"""
        self.assertIsNone(login.official_login_url(URL.encode()))
        for source in ("accounts.google.com.example.test", "accounts.google.com:8443", "x@accounts.google.com"):
            self.assertIsNone(login.official_login_url(URL.replace("accounts.google.com", source).encode() + b"\n"))
        for suffix in (b"#", b"\\broken"):
            self.assertIsNone(login.official_login_url(URL.encode() + suffix + b"\n"))
            self.assertEqual(login.official_login_url(URL.encode() + suffix + b"\n" + URL.encode() + b"\n"), URL)
        self.assertEqual(login.official_login_url(b"Go to " + URL.encode() + b"\x1b[0m\r\n"), URL)

    def test_login_holds_runner_slot_and_revokes_previous_confirmation(self) -> None:
        """공급자 호출과 로그인 충돌, 잘못된 ID, 취소 및 계정 확인 재사용 차단"""
        session = Mock(id="new-session", finished=Event(), cancelled=Event())
        session.status.return_value = {"state": "pending", "login_id": session.id}
        with AntigravityRunner(("127.0.0.1", 0), "a" * 32, "sample", "e" * 64, confirmed=True) as runner:
            with patch("antigravity_server.LoginSession", return_value=session) as start:
                self.assertEqual(runner.login_request("start", None, None)["state"], "pending")
                self.assertEqual(runner.login_request("start", None, None)["login_id"], session.id)
                start.assert_called_once()
            self.assertFalse(runner.confirmed)
            self.assertEqual(runner.account_status(), "unknown")
            self.assertEqual(runner.models()["error_code"], "configuration")
            self.assertEqual(runner.login_request("cancel", "other-session", None), {"state": "expired"})
            self.assertFalse(session.cancelled.is_set())
            runner.login_request("cancel", session.id, None)
            self.assertTrue(session.cancelled.is_set())
            session.submit.return_value = False
            session.finished.set()
            session.status.return_value = {"state": "cancelled"}
            self.assertEqual(runner.login_request("submit", session.id, "fixture-code"), {"state": "cancelled"})

    @unittest.skipUnless(sys.platform == "linux", "Linux PTY 필요")
    def test_linux_pty_with_synthetic_cli(self) -> None:
        """실제 PTY로 공식 CLI의 대화형 승인 코드 수신과 종료 흐름 대체 검증"""
        with tempfile.TemporaryDirectory() as root:
            script = Path(root) / "fixture.py"
            script.write_text(
                f"import sys\nassert sys.stdin.isatty() and sys.stdout.isatty()\n"
                f"print({URL!r}, flush=True)\n"
                "sys.exit(0 if input() == 'fixture/one-time+code' else 1)\n",
                encoding="utf-8",
            )
            with (
                patch.object(login.agy, "AGY_BINARY", Path(sys.executable)),
                patch.object(login.agy, "FIXTURE_FILE", script),
                patch.object(login.agy, "SESSION_FLAGS", (str(script),)),
                patch.object(login.agy, "require_version"),
                patch.object(login.agy, "login_status", return_value=0),
            ):
                session = login.LoginSession()
                try:
                    deadline = monotonic() + 3
                    while "auth_url" not in session.status(include_link=True) and monotonic() < deadline:
                        sleep(0.02)
                    self.assertEqual(session.status(include_link=True).get("auth_url"), URL)
                    self.assertTrue(session.submit("fixture/one-time+code"))
                    self.assertFalse(session.submit("fixture/one-time+code"))
                    self.assertTrue(session.finished.wait(3))
                    self.assertEqual(session.status(include_link=True), {"state": "authenticated"})
                finally:
                    session.cancelled.set()
                    self.assertTrue(session.finished.wait(4))
