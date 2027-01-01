"""모의 공식 CLI와 실제 루프백 HTTP를 사용한 Antigravity 읽기 PoC 검증"""

import json
import signal
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile
from threading import Event, Thread
from time import monotonic, time
from unittest.mock import patch
from uuid import uuid4

from adapters import antigravity as agy
from antigravity_server import CANCEL_PATH, EXECUTE_PATH, MODELS_PATH, READINESS_PATH, STATUS_PATH, AntigravityRunner


TOKEN = "p" * 32
EXPECTED = "fixture contents"
SHA = "a" * 64
PROFILE = {
    "profile_id": "antigravity-read",
    "runtime": "antigravity_cli",
    "antigravity": {"model_id": "gemini-helium", "effort": "low"},
}


def usage(weekly: float = 0.8, five_hours: float = 0.7) -> bytes:
    """두 한도 창을 가진 고정 CLI 사용량 응답"""
    return json.dumps({"status": "SUCCESS", "command": {"name": "usage", "data": {"groups": [{"buckets": [
        {"id": "gemini-weekly", "remaining_fraction": weekly, "reset_time": "2031-01-05T00:00:00Z"},
        {"id": "gemini-5h", "remaining_fraction": five_hours, "reset_time": "2031-01-01T05:00:00Z"},
    ]}]}}}).encode()


def output(*, tool: str = "read_file", structured: str = EXPECTED) -> bytes:
    """고정 읽기 도구와 구조화 결과를 담은 스트리밍 이벤트"""
    events = [
        {"event": "init", "init": {"cwd": "/workspace", "model": "gemini-helium", "permission_mode": "request-review"}},
        {"event": "step_update", "step_update": {
            "step_type": "tool", "state": "DONE", "tool_name": tool, "tool_info": {"output": EXPECTED},
        }},
        {"event": "result", "result": {"status": "SUCCESS", "structured_output": {"text": structured}}},
    ]
    return "\n".join(map(json.dumps, events)).encode()


class AntigravityHttpTests(unittest.TestCase):
    """Agent Server의 인증·선택·중단을 실제 HTTP 연결에서 검증"""

    def setUp(self) -> None:
        """공급자 통신 대체와 임시 포트 서버 기동"""
        self.enterContext(patch.object(agy, "_check_local_settings"))
        self.cli = self.enterContext(patch.object(agy, "invoke", side_effect=self._invoke))
        self.server = AntigravityRunner(("127.0.0.1", 0), TOKEN, EXPECTED, SHA, confirmed=True)
        thread = Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        self.request = {
            "attempt": {key: str(uuid4()) for key in ("task_id", "run_id", "attempt_id")},
            "profile": PROFILE,
            "workspace": {"workspace_id": "poc-fixture", "snapshot_sha": SHA},
            "instruction": "poc:antigravity-read",
            "permission_profile": "read-only",
            "deadline": int(time()) + 10,
        }

    def _invoke(self, args: tuple[str, ...], _deadline: float, _cancelled: Event) -> tuple[int, bytes, bytes]:
        """명령별 정규화 이전의 고정 CLI 응답 반환"""
        if args == ("--version",):
            return 0, b"agy 1.6.4\n", b""
        if args[-1] == "--status":
            return 0, b"", b""
        if args[-1] == "models":
            return 0, b"gemini-helium-low\tGemini Helium (Low)", b""
        if args[-2:] == ("usage", "--json"):
            return 0, usage(), b""
        return 0, output(), b""

    def post(self, path: str, request: object, *, token: str = TOKEN) -> tuple[int, dict]:
        """특정 내부 경로의 HTTP 상태와 인증된 JSON 응답 반환"""
        with_connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=6)
        try:
            with_connection.request("POST", path, json.dumps(request), {
                "Authorization": f"Bearer {token}", "Content-Type": "application/json",
            })
            response = with_connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            with_connection.close()

    def test_model_and_effort_reach_a_single_vendor_run(self) -> None:
        """준비 조회 후 같은 조건을 재검사하고 고정 프롬프트에 모델·강도를 한 번만 전달"""
        status, readiness = self.post(READINESS_PATH, PROFILE)
        self.assertEqual(status, 200)
        self.assertTrue(readiness["ready"])
        self.assertTrue(readiness["credits_blocked"])
        status, result = self.post(EXECUTE_PATH, self.request)
        self.assertEqual((status, result), (200, {
            "status": "completed", "attempt": self.request["attempt"], "summary": EXPECTED,
        }))
        args = self.cli.call_args.args[0]
        self.assertEqual(args[args.index("--model") + 1], "gemini-helium")
        self.assertEqual(args[args.index("--effort") + 1], "low")
        self.assertEqual(args[args.index("-p") + 1], agy.FIXTURE_PROMPT)
        settings = json.loads(args[args.index("--settings") + 1])
        self.assertFalse(settings["useG1Credits"])
        self.assertIn("write_file(*)", settings["permissions"]["deny"])
        self.assertEqual(self.post(EXECUTE_PATH, self.request)[1]["status"], "failed")
        self.assertEqual(sum("-p" in call.args[0] for call in self.cli.call_args_list), 1)

    def test_catalog_only_lists_live_supported_combinations(self) -> None:
        """계정이 지원하는 허용 모델·강도만 조회하고 인증이나 추론 실행 요청을 우회하지 않음"""
        def listed(args: tuple[str, ...], deadline: float, cancelled: Event) -> tuple[int, bytes, bytes]:
            """계정에 따라 다른 모델과 강도를 포함한 CLI 목록 구성"""
            if args[-1] == "models":
                return 0, (
                    b"gemini-helium-low  Helium\ngemini-helium-medium  Helium\n"
                    b"gemini-4-neon-xhigh  Neon\nclaude-unknown-high  Other\n"
                ), b""
            return self._invoke(args, deadline, cancelled)

        self.cli.side_effect = listed
        self.assertEqual(self.post(MODELS_PATH, {}, token="bad")[0], 401)
        self.assertEqual(self.post(MODELS_PATH, {"model_id": "gemini-helium"})[0], 422)
        self.cli.assert_not_called()
        status, body = self.post(MODELS_PATH, {})
        self.assertEqual((status, body), (200, {"models": [
            {"model_id": "gemini-4-neon", "efforts": ["xhigh"]},
            {"model_id": "gemini-helium", "efforts": ["low", "medium"]},
        ]}))
        self.assertFalse(any("-p" in call.args[0] or "usage" in call.args[0] for call in self.cli.call_args_list))
        self.server.confirmed = False
        self.assertEqual(self.post(MODELS_PATH, {})[1], {"models": [], "error_code": "authentication"})

    def test_status_verifies_provider_and_login_without_model_call(self) -> None:
        """인증된 공급자 식별과 공식 로그인 상태 조회에서 추론·한도 호출 제외"""
        self.assertEqual(self.post(STATUS_PATH, {}, token="invalid")[0], 401)
        self.assertEqual(self.post(STATUS_PATH, {"check_account": 0})[0], 422)
        self.assertEqual(self.post(STATUS_PATH, {"check_account": False}), (200, {
            "runtime": "antigravity_cli", "account_status": "unknown",
        }))
        self.cli.assert_not_called()
        self.assertEqual(self.post(STATUS_PATH, {}), (200, {"runtime": "antigravity_cli", "account_status": "authenticated"}))
        self.assertEqual([call.args[0][-1] for call in self.cli.call_args_list], ["--version", "--status"])
        self.cli.side_effect = [(0, b"agy 1.6.4", b""), (1, b"", b"credential detail")]
        self.assertEqual(self.post(STATUS_PATH, {}), (200, {"runtime": "antigravity_cli", "account_status": "login_required"}))

    def test_login_status_and_plan_confirmation_remain_independent(self) -> None:
        """로그인되어도 개인 유료 플랜 확인이 없거나 로그아웃하면 모델 조회·실행 차단"""
        self.server.confirmed = False
        self.assertEqual(self.post(STATUS_PATH, {})[1]["account_status"], "authenticated")
        self.cli.reset_mock()
        unconfirmed = self.post(READINESS_PATH, PROFILE)[1]
        self.assertEqual(unconfirmed["account_state"], "authenticated")
        self.assertEqual((unconfirmed["ready"], unconfirmed["error_code"]), (False, "authentication"))
        self.assertEqual(self.post(MODELS_PATH, {})[1], {"models": [], "error_code": "authentication"})
        self.assertEqual(self.post(EXECUTE_PATH, self.request)[1]["error_code"], "authentication")
        self.assertTrue(all(call.args[0][-1] in ("--version", "--status") for call in self.cli.call_args_list))

        def logged_out(args: tuple[str, ...], deadline: float, cancelled: Event) -> tuple[int, bytes, bytes]:
            """플랜 확인이 있었던 사용자가 공식 CLI에서 로그아웃한 상태 모사"""
            if args[-2:] == ("login", "--status"):
                return 1, b"", b"unavailable account"
            return self._invoke(args, deadline, cancelled)

        second_attempt = {key: str(uuid4()) for key in self.request["attempt"]}
        for path, request, key, expected in (
            (STATUS_PATH, {}, "account_status", "login_required"),
            (MODELS_PATH, {}, "error_code", "authentication"),
            (READINESS_PATH, PROFILE, "error_code", "authentication"),
            (EXECUTE_PATH, {**self.request, "attempt": second_attempt}, "error_code", "authentication"),
        ):
            with self.subTest(path=path):
                self.server.confirmed = True
                self.cli.reset_mock()
                self.cli.side_effect = logged_out
                self.assertEqual(self.post(path, request)[1][key], expected)
                self.assertFalse(self.server.confirmed)
                self.assertTrue(all(call.args[0][-1] in ("--version", "--status") for call in self.cli.call_args_list))

                self.cli.side_effect = self._invoke
                self.assertEqual(self.post(STATUS_PATH, {})[1]["account_status"], "authenticated")
                self.cli.reset_mock()
                self.assertEqual(self.post(MODELS_PATH, {})[1], {"models": [], "error_code": "authentication"})
                self.cli.assert_not_called()
                self.assertEqual(self.post(READINESS_PATH, PROFILE)[1]["error_code"], "authentication")
                self.assertEqual([call.args[0][-1] for call in self.cli.call_args_list], ["--version", "--status"])

    def test_stale_positive_quota_never_reaches_model_execution(self) -> None:
        """두 창 중 하나라도 갱신 시각이 지났으면 양수 잔량으로 실행 금지"""
        def stale(args: tuple[str, ...], deadline: float, cancelled: Event) -> tuple[int, bytes, bytes]:
            """확인 시각 이전에 종료된 주간 창의 양수 잔량 구성"""
            if args[-2:] == ("usage", "--json"):
                return 0, usage().replace(b"2031-01-05", b"2020-01-05"), b""
            return self._invoke(args, deadline, cancelled)

        self.cli.side_effect = stale
        state = self.post(READINESS_PATH, PROFILE)[1]
        self.assertEqual((state["account_state"], state["paid_subscription"], state["credits_blocked"]),
                         ("authenticated", True, True))
        self.assertFalse(state["ready"])
        self.assertNotIn("included_quota_available", state)
        self.assertEqual(self.post(EXECUTE_PATH, self.request)[1]["error_code"], "configuration")
        self.assertFalse(any("-p" in call.args[0] for call in self.cli.call_args_list))

    def test_profile_and_fixture_constraints(self) -> None:
        """토큰, 작업 공간 해시, 임의 지시와 지원되지 않는 강도 거절"""
        self.assertEqual(self.post(READINESS_PATH, PROFILE, token="bad")[0], 401)
        for overrides in (
            {"instruction": "different prompt"},
            {"workspace": {"workspace_id": "poc-fixture", "snapshot_sha": "b" * 64}},
            {"permission_profile": "write"},
        ):
            self.assertEqual(self.post(EXECUTE_PATH, {**self.request, **overrides})[0], 422)
        unknown = {**PROFILE, "antigravity": {"model_id": "gemini-helium", "effort": "max"}}
        self.assertEqual(self.post(READINESS_PATH, unknown)[1]["error_code"], "configuration")
        self.cli.assert_not_called()

    def test_exhausted_quota_and_unknown_catalog_prevent_execution(self) -> None:
        """모델·강도 조회 실패와 확인된 구독 소진 시 프롬프트 전송 차단"""
        mismatch = {**PROFILE, "antigravity": {"model_id": "gemini-helium", "effort": "high"}}
        self.assertEqual(self.post(READINESS_PATH, mismatch)[1]["error_code"], "configuration")

        def exhausted(args: tuple[str, ...], deadline: float, cancelled: Event) -> tuple[int, bytes, bytes]:
            """두 한도 중 5시간 한도만 소진된 응답 구성"""
            if args[-2:] == ("usage", "--json"):
                return 0, usage(five_hours=0), b""
            return self._invoke(args, deadline, cancelled)

        self.cli.side_effect = exhausted
        result = self.post(EXECUTE_PATH, self.request)[1]
        self.assertEqual((result["status"], result["error_code"]), ("failed", "subscription_limit"))
        self.assertIsInstance(result["quota_reset_at"], int)
        self.assertFalse(any("-p" in call.args[0] for call in self.cli.call_args_list))

    def test_cancel_is_bound_to_the_current_attempt(self) -> None:
        """같은 시도만 취소하며 CLI 종료 확인 뒤 취소 응답 전송"""
        entered = Event()
        terminated = Event()

        def waiting(args: tuple[str, ...], deadline: float, cancelled: Event) -> tuple[int, bytes, bytes]:
            """취소되면 정리 완료를 표시하는 모의 CLI"""
            if "-p" in args:
                entered.set()
                if not cancelled.wait(timeout=2):
                    raise agy.AgyError("timeout")
                terminated.set()
                raise agy.AgyError("cancelled")
            return self._invoke(args, deadline, cancelled)

        self.cli.side_effect = waiting
        with ThreadPoolExecutor(max_workers=1) as executor:
            active = executor.submit(self.post, EXECUTE_PATH, self.request)
            self.assertTrue(entered.wait(timeout=2))
            unrelated = {**self.request["attempt"], "attempt_id": str(uuid4())}
            self.assertEqual(self.post(STATUS_PATH, {"attempt": unrelated})[1]["state"], "unknown")
            self.assertEqual(self.post(STATUS_PATH, {"attempt": self.request["attempt"]})[1]["state"], "running")
            self.assertEqual(self.post(CANCEL_PATH, unrelated)[1], {"stopped": False})
            self.assertEqual(self.post(CANCEL_PATH, self.request["attempt"])[1], {"stopped": True})
            self.assertTrue(terminated.is_set())
            result = active.result()[1]
            self.assertEqual(result["status"], "cancelled")
            self.assertEqual(self.post(STATUS_PATH, {"attempt": self.request["attempt"]})[1]["result"], result)


class AntigravityAdapterTests(unittest.TestCase):
    """CLI 원문을 폐기하고 적용 설정·위임 명령을 검증"""

    def test_read_mismatch_tool_denial_and_incomplete_quota(self) -> None:
        """누락 한도 및 종료 0인 도구 거절·결과 불일치도 실패 처리"""
        for data, stderr, error in (
            (output(structured="different"), b"", "invalid_response"),
            (output(tool="run_command"), b"", "permission_denied"),
            (output(), b"tool requires approval", "permission_denied"),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(agy.AgyError, error):
                agy._read_result(data, stderr, 0, EXPECTED)
        with self.assertRaisesRegex(agy.AgyError, "configuration"):
            agy._quota(b'{"status":"SUCCESS","command":{"name":"usage","data":{"groups":[]}}}')

    def test_credit_setting_must_explicitly_disable_overages(self) -> None:
        """크레딧 차단이 불명확하거나 대체 API 모드이면 준비 검사 거절"""
        with TemporaryDirectory() as directory, patch.object(agy, "AGY_HOME", Path(directory)):
            settings = Path(directory) / ".gemini" / "antigravity-cli" / "settings.json"
            settings.parent.mkdir(parents=True)
            for data, error in (
                ({}, "credits_not_blocked"),
                ({"useG1Credits": True}, "credits_not_blocked"),
                ({"useG1Credits": False, "modelProvider": "gemini"}, "authentication"),
                ({"useG1Credits": False, "gcp": {"project": "unapproved-project"}}, "authentication"),
            ):
                settings.write_text(json.dumps(data), encoding="utf-8")
                with self.subTest(data=data), self.assertRaisesRegex(agy.AgyError, error):
                    agy._check_local_settings()

    def test_default_effort_and_timeout_are_preserved(self) -> None:
        """강도 미지정은 공급자 기본값을 사용하고 시간 초과 원인 보존"""
        with patch.object(agy, "invoke", return_value=(0, output(), b"")) as fake:
            options = agy.ModelOptions.parse({"model_id": "gemini-helium"})
            agy.execute(options, EXPECTED, monotonic() + 2, Event())
            self.assertNotIn("--effort", fake.call_args.args[0])
            fake.side_effect = agy.AgyError("timeout")
            with self.assertRaisesRegex(agy.AgyError, "timeout"):
                agy.execute(options, EXPECTED, monotonic() + 2, Event())

    def test_invoke_filters_environment_and_reaps_process_group(self) -> None:
        """자식 환경의 민감정보 상속 차단과 종료·강제 종료 신호 검증"""
        with (
            patch.object(agy, "TemporaryFile", side_effect=lambda **_: TemporaryFile()),
            patch.object(agy.subprocess, "Popen") as popen,
            patch.object(agy.os, "killpg", create=True) as kill_group,
            patch.object(agy.signal, "SIGKILL", 9, create=True),
            patch.dict(agy.os.environ, {"GEMINI_API_KEY": "test-key", "AGY_ADC_AUTH": "true", "GITHUB_TOKEN": "test-token"}),
        ):
            process = popen.return_value
            process.pid = 123
            process.returncode = 0
            process.poll.return_value = 0
            self.assertEqual(agy.invoke(("--version",), monotonic() + 2, Event()), (0, b"", b""))
        kwargs = popen.call_args.kwargs
        self.assertTrue(kwargs["start_new_session"])
        self.assertEqual(kwargs["env"]["HOME"], str(agy.AGY_HOME))
        self.assertTrue({"GEMINI_API_KEY", "AGY_ADC_AUTH", "GITHUB_TOKEN"}.isdisjoint(kwargs["env"]))
        self.assertEqual([call.args for call in kill_group.call_args_list], [(123, signal.SIGTERM), (123, 9)])
