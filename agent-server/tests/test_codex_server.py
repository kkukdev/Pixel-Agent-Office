"""공급자 접속 없이 공식 로그인 상태 전이와 Codex 읽기 계약 검증"""

import json
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path
from threading import Event, Thread
from time import time
from unittest.mock import Mock, patch
from uuid import uuid4

import codex_server
from adapters import codex_app_server as app


LOGIN_ID = str(uuid4())
AUTH_URL = "https://auth.openai.com/oauth/authorize?redirect_uri=http%3A%2F%2F127.0.0.1%3A1455%2Fauth%2Fcallback"
TOKEN = "t" * 32


class CodexAccountTests(unittest.TestCase):
    """실계정 대신 공식 RPC 응답으로 계정 제어와 승인 URL 경계 검증"""

    def setUp(self) -> None:
        """임시 계정 세션과 기본 미로그인 상태 구성"""
        self.scratch = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.account = app.CodexAccount(self.scratch)
        self.addCleanup(self.account.close)
        self.session = Mock(spec=app.AppServer)
        self.session.completion.return_value = None
        self.start = {"type": "chatgpt", "loginId": LOGIN_ID, "authUrl": AUTH_URL}
        self.read: dict = {"account": None}
        self.limits: dict = {}
        self.session.call.side_effect = self._respond
        self.launch = self.enterContext(patch.object(app, "AppServer", return_value=self.session))

    def _respond(self, method: str, params: dict, deadline: float) -> dict:
        """허용 계정·기본 포함량 읽기만 모사하고 그 외 호출 검출"""
        if method == "account/login/start":
            self.assertEqual(params, {"type": "chatgpt", "useHostedLoginSuccessPage": True})
            return self.start
        if method == "account/read":
            self.assertEqual(params, {"refreshToken": False})
            return self.read
        if method == "account/login/cancel":
            self.assertEqual(params, {"loginId": LOGIN_ID})
            return {"status": "canceled"}
        if method == "account/rateLimits/read":
            self.assertEqual(params, {})
            return self.limits
        self.assertEqual(method, "account/logout")
        self.read = {"account": None}
        return {}

    def test_browser_approval_duplicate_start_account_read_and_logout(self) -> None:
        """중복 동의 시작을 합치고 공식 완료 후 플랜만 분류하며 로그아웃 확인"""
        self.assertEqual(self.account.request("status"), {"state": "login_required"})
        started = self.account.request("start")
        self.assertEqual(started, {"state": "pending", "login_id": LOGIN_ID, "auth_url": AUTH_URL})
        self.assertEqual(self.account.request("start"), started)
        self.assertEqual(self.account.request("status"), {"state": "pending", "login_id": LOGIN_ID})
        self.assertEqual(sum(call.args[0] == "account/login/start" for call in self.session.call.call_args_list), 1)
        self.session.completion.return_value = True
        self.read = {"account": {"type": "chatgpt", "planType": "free", "email": "private@example.test"}}
        self.assertEqual(self.account.request("status"), {"state": "plan_unconfirmed"})
        self.read["account"]["planType"] = "plus"
        self.assertEqual(self.account.request("status"), {"state": "authenticated"})
        self.assertEqual(self.account.request("logout"), {"state": "login_required"})
        self.session.close.assert_called_once()
        self.assertEqual(self.account.request("status"), {"state": "login_required"})
        self.assertEqual(self.launch.call_count, 2)

    def test_denial_stale_cancellation_and_expiry_without_browser_polling(self) -> None:
        """동의 거절, 다시 시작, 다른 로그인 취소 무시와 타이머 만료 확인"""
        self.account.request("start")
        self.session.completion.return_value = False
        self.assertEqual(self.account.request("status"), {"state": "denied"})
        self.session.completion.return_value = None
        self.account.request("start")
        self.assertEqual(self.account.request("cancel", str(uuid4()))["state"], "pending")
        self.assertEqual(self.account.request("cancel", LOGIN_ID)["state"], "cancelled")
        self.account.request("start")
        with patch.object(app, "monotonic", return_value=app.monotonic() + app.LOGIN_SECONDS + 1):
            self.account.tick()
        self.assertEqual(self.account.request("status"), {"state": "expired"})
        self.assertIsNone(self.account.pending)

    def test_non_official_link_or_callback_closes_listener(self) -> None:
        """공식 도메인이어도 다른 콜백과 중복 콜백 주소를 폐기"""
        for url in (
            AUTH_URL.replace("auth.openai.com", "example.test"),
            AUTH_URL.replace("1455", "8081"),
            AUTH_URL + "&redirect_uri=http%3A%2F%2F127.0.0.1%3A1457%2Fauth%2Fcallback",
        ):
            with self.subTest(url=url):
                self.start["authUrl"] = url
                self.assertEqual(self.account.request("start"), {"state": "failed"})
                self.assertIsNone(self.account.pending)
        self.assertEqual(self.session.close.call_count, 3)

    def test_models_require_finished_chatgpt_login(self) -> None:
        """로그아웃·API 키·동의 대기 상태에서 공식 모델 목록 호출 차단"""
        blocked = {"models": [], "error_code": "authentication"}
        self.assertEqual(self.account.models(), blocked)
        self.read = {"account": {"type": "apiKey"}}
        self.assertEqual(self.account.models(), blocked)
        self.account.request("start")
        self.assertEqual(self.account.models(), blocked)
        self.session.models.assert_not_called()

        self.session.completion.return_value = True
        self.read = {"account": {"type": "chatgpt", "planType": "plus"}}
        self.session.models.return_value = [{"model_id": "codex-example", "efforts": ["minimal"]}]
        self.assertEqual(self.account.models(), {"models": self.session.models.return_value})
        self.session.models.assert_called_once()

    def test_paid_account_limit_read_never_confirms_credit_block_or_unlocks_runner(self) -> None:
        """공식 한도 잔량·소진·갱신을 읽어도 크레딧 상태나 리셋을 조작하지 않음"""
        self.assertEqual(self.account.readiness(), {
            "ready": False, "account_state": "login_required", "error_code": "authentication",
        })
        self.read = {"account": {"type": "chatgpt", "planType": "free"}}
        self.assertFalse(self.account.readiness()["paid_subscription"])
        self.assertFalse(any(call.args[0] == "account/rateLimits/read" for call in self.session.call.call_args_list))
        self.read["account"]["planType"] = "plus"
        now = int(time())
        first = {"usedPercent": 20, "resetsAt": now + 3600}
        second = {"usedPercent": 40, "resetsAt": now + 86400}
        bucket = {"limitId": "codex", "primary": first, "secondary": second, "credits": {"hasCredits": False}}
        self.limits = {"rateLimitsByLimitId": {"codex": bucket}, "rateLimitResetCredits": {"availableCount": 2}}
        self.session.call.reset_mock()
        state = self.account.readiness()
        self.assertEqual(state["account_state"], "authenticated")
        self.assertTrue(state["paid_subscription"])
        self.assertTrue(state["included_quota_available"])
        self.assertFalse(state["ready"])
        self.assertNotIn("credits_blocked", state)
        self.assertEqual(state["error_code"], "credits_not_blocked")
        self.assertEqual([call.args[0] for call in self.session.call.call_args_list], ["account/read", "account/rateLimits/read"])

        first["usedPercent"] = second["usedPercent"] = 100
        state = self.account.readiness()
        self.assertFalse(state["included_quota_available"])
        self.assertEqual(state["quota_reset_at"], second["resetsAt"])
        first["usedPercent"] = second["usedPercent"] = 20
        first["resetsAt"] = now - 1
        self.assertNotIn("included_quota_available", self.account.readiness())
        self.limits = {"rateLimitsByLimitId": {"other": bucket}}
        self.assertNotIn("included_quota_available", self.account.readiness())


class AppServerProtocolTests(unittest.TestCase):
    """실제 로컬 파이프로 JSONL 계정 메시지 순서와 버전 차단 확인"""

    def test_version_mismatch_never_starts_app_server(self) -> None:
        """고정 버전과 이름이 비슷한 알파도 공식 연결 미지원 처리"""
        with patch.object(app.codex, "_invoke", return_value=(0, b"codex-cli 0.180.0-alpha.5.1")), patch.object(app.subprocess, "Popen") as spawn:
            self.assertRaisesRegex(app.AppServerError, "unsupported_version", app.AppServer, Path.cwd(), app.monotonic() + 3)
            spawn.assert_not_called()

    def test_stdio_handshake_and_completion_before_rpc_reply(self) -> None:
        """initialize 이후 로그인 완료 알림이 응답보다 먼저 와도 잃지 않는지 확인"""
        fake = """
import json
import sys
seen = []
for line in sys.stdin:
    message = json.loads(line)
    seen.append(message["method"])
    if "id" not in message:
        continue
    if message["method"] == "account/login/start":
        assert seen == ["initialize", "initialized", "account/login/start"]
        print(json.dumps({"method": "account/login/completed",
                          "params": {"loginId": "test-login", "success": True}}), flush=True)
    print(json.dumps({"id": message["id"], "result": {}}), flush=True)
"""
        popen = subprocess.Popen
        with tempfile.TemporaryDirectory() as scratch, patch.object(
            app.codex, "_invoke", return_value=(0, b"codex-cli 0.180.0"),
        ), patch.object(
            app.subprocess, "Popen", side_effect=lambda _, **opts: popen([sys.executable, "-B", "-c", fake], **opts),
        ), patch.object(app.codex, "_stop_group", side_effect=lambda process: process.wait(timeout=3)):
            session = app.AppServer(Path(scratch), app.monotonic() + 3)
            try:
                self.assertEqual(session.call("account/login/start", {"type": "chatgpt"}, app.monotonic() + 3), {})
                self.assertTrue(session.completion("test-login"))
                self.assertIsNone(session.completion("test-login"))
            finally:
                session.close()

    def test_model_list_paginates_and_only_retains_supported_selection_values(self) -> None:
        """공식 모델 목록의 실행 ID와 지원 강도만 반환하고 목록 RPC 이외 호출 방지"""
        session = object.__new__(app.AppServer)
        entry = {
            "id": "preset-test", "model": "codex-example", "hidden": False, "description": "private metadata",
            "supportedReasoningEfforts": [{"reasoningEffort": "minimal"}, {"reasoningEffort": "high"}],
        }
        seen = []

        def respond(method: str, params: dict, _deadline: float) -> dict:
            """페이지 커서를 대조하고 계정별 모델 목록 이외 RPC 차단"""
            self.assertEqual(method, "model/list")
            seen.append(params.copy())
            if "cursor" not in params:
                return {"data": [entry, {**entry, "hidden": True}, {**entry, "inputModalities": ["image"]}], "nextCursor": "next"}
            self.assertEqual(params["cursor"], "next")
            return {"data": [{**entry, "model": "codex-other", "supportedReasoningEfforts": []}]}

        with patch.object(session, "call", side_effect=respond):
            self.assertEqual(session.models(app.monotonic() + 3), [
                {"model_id": "codex-example", "efforts": ["minimal", "high"]},
                {"model_id": "codex-other", "efforts": []},
            ])
        self.assertFalse(seen[0]["includeHidden"])
        with patch.object(session, "call", return_value={"data": [], "nextCursor": "repeated"}):
            self.assertRaises(app.AppServerError, session.models, app.monotonic() + 3)


class CodexRunnerTests(unittest.TestCase):
    """인증된 루프백 HTTP로 무과금 샘플과 읽기·취소 경계 검증"""

    def setUp(self) -> None:
        """읽기 모의 옵션이 활성화된 임시 샘플 서버 준비"""
        self.account = Mock(spec=app.CodexAccount)
        self.account.readiness.return_value = {"ready": False, "error_code": "credits_not_blocked"}
        self.fixture = Path(__file__).resolve().parents[1] / "fixtures" / "workspace.txt"
        self.server = codex_server.CodexRunner(("127.0.0.1", 0), TOKEN, self.account, self.fixture, fixture_only=True)
        thread = Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        self.payload = {
            "attempt": {key: str(uuid4()) for key in ("task_id", "run_id", "attempt_id")},
            "profile": {"runtime": "codex_cli", "profile_id": "codex-read"},
            "instruction": "poc:codex-read", "permission_profile": "read-only", "deadline": int(time()) + 30,
            "workspace": self.server.workspace.copy(),
        }

    def _post(self, endpoint: str, data: dict, token: str = TOKEN) -> tuple[int, dict]:
        """실제 내부 HTTP 규약으로 샘플 요청 전송"""
        client = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            client.request("POST", f"/internal/runtime/{endpoint}", json.dumps(data), {
                "Authorization": f"Bearer {token}", "Content-Type": "application/json",
            })
            response = client.getresponse()
            return response.status, json.load(response)
        finally:
            client.close()

    def test_default_readiness_and_execute_block_live_models(self) -> None:
        """계정 조회와 무관하게 실 실행을 차단하고 허용 샘플만 로컬 읽기"""
        self.assertEqual(self._post("status", {"check_account": False}), (200, {
            "runtime": "codex_cli", "account_status": "unknown",
        }))
        self.assertEqual(self._post("readiness", self.payload["profile"]), (200, {
            "ready": False, "error_code": "credits_not_blocked",
        }))
        self.server.fixture_only = False
        self.assertEqual(self._post("execute", self.payload)[1]["error_code"], "credits_not_blocked")
        self.server.fixture_only = True
        self.assertEqual(self._post("execute", self.payload, "bad")[0], 401)
        self.assertEqual(self._post("execute", {**self.payload, "instruction": "anything"})[0], 422)
        self.assertEqual(self._post("execute", {**self.payload, "deadline": int(time()) - 1})[1]["status"], "timed_out")
        self.assertEqual(self._post("execute", self.payload), (200, {
            "attempt": self.payload["attempt"], "status": "completed", "summary": self.fixture.read_text(encoding="utf-8").strip(),
        }))
        self.assertEqual(self._post("execute", self.payload)[1]["error_code"], "configuration")
        self.account.request.assert_not_called()

    def test_cancel_applies_only_to_the_exact_active_attempt(self) -> None:
        """실제 HTTP 동시 요청에서 다른 시도에는 영향 없이 취소와 정리 확인"""
        reading, release = Event(), Event()

        def read(_: Path) -> bytes:
            """시도 등록 이후 취소 요청이 올 때까지 샘플 읽기 완료 지연"""
            reading.set()
            self.assertTrue(release.wait(3))
            return self.fixture.read_bytes()

        with patch.object(codex_server, "read_fixture_bytes", side_effect=read), ThreadPoolExecutor() as pool:
            result = pool.submit(self._post, "execute", self.payload)
            self.assertTrue(reading.wait(2))
            other = {**self.payload["attempt"], "attempt_id": str(uuid4())}
            self.assertEqual(self._post("status", {"attempt": other})[1]["state"], "unknown")
            self.assertEqual(self._post("status", {"attempt": self.payload["attempt"]})[1]["state"], "running")
            self.assertEqual(self._post("cancel", other), (200, {"stopped": False}))
            active = self.server.active
            self.assertIsNotNone(active)
            stopped = pool.submit(self._post, "cancel", self.payload["attempt"])
            try:
                self.assertTrue(active.cancelled.wait(2))
            finally:
                release.set()
            self.assertEqual(stopped.result(), (200, {"stopped": True}))
            self.assertEqual(result.result()[1]["status"], "cancelled")

    def test_attempt_status_is_bound_to_process_and_identity(self) -> None:
        """같은 Runner의 종료 결과만 조회되고 새 인스턴스에는 이전 결과가 없음"""
        attempt = self.payload["attempt"]
        query = {"attempt": attempt}
        self.assertEqual(self._post("status", query, "bad")[0], 401)
        completed = self._post("execute", self.payload)[1]
        self.assertEqual(self._post("status", query), (200, {
            "runtime": "codex_cli", "attempt": attempt, "state": "finished", "result": completed,
        }))
        with codex_server.CodexRunner(("127.0.0.1", 0), TOKEN, self.account, self.fixture, fixture_only=True) as restarted:
            self.assertEqual(restarted.status(attempt)["state"], "unknown")
            self.assertFalse(restarted.cancel(codex_server.parse_attempt(attempt)))
        self.account.request.assert_not_called()

    def test_model_list_does_not_unlock_readiness_or_execute(self) -> None:
        """인증된 모델 목록 조회 직후에도 실행기 준비·실행 차단 유지"""
        self.server.fixture_only = False
        catalog = {"models": [{"model_id": "codex-example", "efforts": ["low"]}]}
        self.account.models.return_value = catalog
        self.assertEqual(self._post("models", {}, "bad")[0], 401)
        self.assertEqual(self._post("models", {"model": "anything"})[0], 422)
        self.assertEqual(self._post("models", {}), (200, catalog))
        self.account.models.assert_called_once_with()
        self.assertEqual(self._post("readiness", self.payload["profile"])[1]["error_code"], "credits_not_blocked")
        self.assertEqual(self._post("execute", self.payload)[1]["error_code"], "credits_not_blocked")
