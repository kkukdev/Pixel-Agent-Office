"""공식 프로토콜 대역과 실제 API·워커·루프백 실행기의 구독 연결 통합 검증"""

import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import UTC, datetime
from hashlib import sha256
from http.server import ThreadingHTTPServer
from importlib import import_module
from pathlib import Path
from threading import Event, Thread
from time import time
from unittest.mock import Mock, patch
from uuid import uuid4

import test_runtime_ui as runtime_ui

from app.modules.runtimes import runtime_profiles
from app.modules.runtimes.contracts import RuntimeAttempt, RuntimeProfile, RuntimeRequest, RuntimeWorkspace
from app.modules.runtimes.runner_transport import RunnerRequestError
from app.modules.runtimes.subscription_client import SubscriptionRunnerClient


SERVER_DIR = runtime_ui.BACKEND_DIR.parent / "agent-server"
FIXTURE = SERVER_DIR / "fixtures" / "workspace.txt"
CODEX_TOKEN = "c" * 32
AGY_TOKEN = "a" * 32
ACCOUNT_PATH = "/api/runtime/runners/codex/account"
LOGIN_ID = str(uuid4())
APPROVAL_URL = "https://auth.openai.com/oauth/authorize?redirect_uri=http%3A%2F%2F127.0.0.1%3A1455%2Fauth%2Fcallback"
BINDING_HEADER = {"X-Office-Action": "runtime-runner-update"}


class SubscriptionConnectionFlowTests(runtime_ui.RuntimeScreenFixture):
    """공급자 네트워크 없이 공식 인증 경계와 샘플 실행 결과를 통합 경로에서 검증"""

    @classmethod
    def setUpClass(cls) -> None:
        """독립 Agent Server 모듈을 테스트에서만 가져오기"""
        with patch.object(sys, "path", [str(SERVER_DIR), *sys.path]):
            cls.codex_server = import_module("codex_server")
            cls.codex_app = import_module("adapters.codex_app_server")
            cls.agy_server = import_module("antigravity_server")

    def _configure_runtime_boundary(self, root: Path) -> None:
        """공급자 RPC·CLI만 대체하고 임시 YAML과 운영 루프백 클라이언트를 연결"""
        self.fixture_text = FIXTURE.read_text(encoding="utf-8").strip()
        self.workspace = RuntimeWorkspace(workspace_id="poc-fixture", snapshot_sha=sha256(FIXTURE.read_bytes()).hexdigest())
        self.settings_path = root / "runtime-profiles.yaml"
        self.enterContext(patch.object(runtime_profiles, "RUNTIME_PROFILES_PATH", self.settings_path))
        self.enterContext(patch.dict(os.environ, {
            "AGENT_SERVER_RUNNER_CODEX_LOCAL_TOKEN": CODEX_TOKEN,
            "AGENT_SERVER_RUNNER_AGY_LOCAL_TOKEN": AGY_TOKEN,
        }))
        os.environ.pop("AGENT_SERVER_RUNTIME_PORT", None)
        os.environ.pop("AGENT_SERVER_RUNTIME_TOKEN", None)

        self.codex_signed_in = False
        self.codex_completion: bool | None = None
        self.codex_session = Mock(spec=self.codex_app.AppServer)
        self.codex_session.call.side_effect = self._codex_rpc
        self.codex_session.completion.side_effect = lambda _: self.codex_completion
        self.codex_session.models.return_value = [{"model_id": "fixture-codex", "efforts": ["minimal"]}]
        self.enterContext(patch.object(self.codex_app, "AppServer", return_value=self.codex_session))
        account = self.codex_app.CodexAccount(root)
        self.addCleanup(account.close)
        self.codex = self.codex_server.CodexRunner(("127.0.0.1", 0), CODEX_TOKEN, account, FIXTURE, fixture_only=True)
        self._serve(self.codex)

        agy_home = root / "agy-home"
        cli_dir = agy_home / ".gemini" / "antigravity-cli"
        cli_dir.mkdir(parents=True)
        (cli_dir / "settings.json").write_text('{"useG1Credits": false}', encoding="utf-8")
        self.enterContext(patch.object(self.agy_server.agy, "AGY_HOME", agy_home))
        self.agy_signed_in = False
        self.agy_exhausted = False
        self.agy_execution = "read"
        self.agy_entered = Event()
        self.cli = self.enterContext(patch.object(self.agy_server.agy, "invoke", side_effect=self._agy_cli))
        self.agy, self.agy_lifetime = self._start_agy(confirmed=False)

        settings = self.settings.model_dump(mode="json", exclude_none=True)
        rules = settings["projects"][runtime_ui.PROJECT_ID]
        rules["workspace"] = self.workspace.model_dump()
        rules["automatic"]["workspace_read"] = "antigravity-read"
        settings["runners"] = {
            "codex-local": {"runtime": "codex_cli", "port": self.codex.server_port},
            "agy-local": {"runtime": "antigravity_cli", "port": self.agy.server_port},
        }
        self.settings_path.write_text(json.dumps(settings), encoding="utf-8")

    def _serve(self, server: ThreadingHTTPServer) -> ExitStack:
        """실제 루프백 HTTP 서비스를 열고 스레드·포트를 테스트 종료에 회수"""
        lifetime = self.enterContext(ExitStack())
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        worker.start()
        lifetime.callback(server.server_close)
        lifetime.callback(worker.join)
        lifetime.callback(server.shutdown)
        return lifetime

    def _start_agy(self, *, confirmed: bool, port: int = 0) -> tuple[ThreadingHTTPServer, ExitStack]:
        """동일한 전용 환경의 Antigravity 서버 시작과 종료 범위 반환"""
        server = self.agy_server.AntigravityRunner(
            ("127.0.0.1", port), AGY_TOKEN, self.fixture_text, self.workspace.snapshot_sha, confirmed=confirmed,
        )
        return server, self._serve(server)

    def _restart_agy(self, *, confirmed: bool) -> None:
        """동일 포트의 프로세스 재시작을 모사하며 기존 YAML 등록은 보존"""
        self.agy_lifetime.close()
        self.agy, self.agy_lifetime = self._start_agy(confirmed=confirmed, port=self.agy.server_port)

    def _codex_rpc(self, method: str, params: dict, _deadline: float) -> dict:
        """공식 계정 명령과 기본 포함량 읽기만 허용하는 공급자 응답 대역"""
        if method == "account/login/start":
            self.assertEqual(params, {"type": "chatgpt", "useHostedLoginSuccessPage": True})
            self.codex_completion = None
            return {"type": "chatgpt", "loginId": LOGIN_ID, "authUrl": APPROVAL_URL}
        if method == "account/login/cancel":
            self.assertEqual(params, {"loginId": LOGIN_ID})
            return {"status": "canceled"}
        if method == "account/read":
            self.assertEqual(params, {"refreshToken": False})
            return {"account": {"type": "chatgpt", "planType": "plus"} if self.codex_signed_in else None}
        if method == "account/rateLimits/read":
            self.assertTrue(self.codex_signed_in)
            return {"rateLimits": {
                "limitId": "codex",
                "primary": {"usedPercent": 30, "resetsAt": int(time()) + 3600},
                "secondary": {"usedPercent": 20, "resetsAt": int(time()) + 86400},
            }}
        self.assertEqual(method, "account/logout")
        self.codex_signed_in = False
        return {}

    def _agy_cli(self, args: tuple[str, ...], _deadline: float, cancelled: Event) -> tuple[int, bytes, bytes]:
        """버전·공식 로그인·모델·한도와 정해진 읽기 프롬프트의 자식 프로세스 결과 모사"""
        if args == ("--version",):
            return 0, b"agy 1.6.4", b""
        if args[-2:] == ("login", "--status"):
            return (0 if self.agy_signed_in else 1), b"", b""
        self.assertTrue(self.agy_signed_in)
        if args[-1] == "models":
            return 0, b"gemini-helium-low gemini-helium-high", b""
        if args[-2:] == ("usage", "--json"):
            buckets = [
                {"id": "gemini-weekly", "remaining_fraction": 1,
                 "reset_time": datetime.fromtimestamp(time() + 86400, UTC).isoformat()},
                {"id": "gemini-5h", "remaining_fraction": 0 if self.agy_exhausted else 1,
                 "reset_time": datetime.fromtimestamp(time() + 3600, UTC).isoformat()},
            ]
            result = {"status": "SUCCESS", "command": {"name": "usage", "data": {"groups": [{"buckets": buckets}]}}}
            return 0, json.dumps(result).encode(), b""
        self.assertEqual(args[-2:], ("-p", self.agy_server.agy.FIXTURE_PROMPT))
        self.assertEqual(args[args.index("--model") + 1], "gemini-helium")
        safe_settings = json.loads(args[args.index("--settings") + 1])
        self.assertFalse(safe_settings["useG1Credits"])
        self.assertEqual(safe_settings["permissions"]["allow"], ["read_file(/workspace/workspace.txt)"])
        if self.agy_execution == "cancel":
            self.agy_entered.set()
            self.assertTrue(cancelled.wait(3))
            raise self.agy_server.agy.AgyError("cancelled")
        if self.agy_execution == "limit":
            self.agy_exhausted = True
            return 1, b"", b"subscription_limit"
        events = [
            {"event": "init", "init": {"permission_mode": "request-review"}},
            {"event": "step_update", "step_update": {
                "step_type": "tool", "tool_name": "read_file", "state": "DONE", "tool_info": {"output": self.fixture_text},
            }},
            {"event": "result", "result": {"status": "SUCCESS", "structured_output": {"text": self.fixture_text}}},
        ]
        return 0, "\n".join(json.dumps(event) for event in events).encode(), b""

    def _bind(self, runtime: str, runner_id: str | None, expected: str | None = None) -> None:
        """관리 API에서 운영자가 선언한 실행기를 등록 또는 명시적으로 해제"""
        result = self.client.put("/api/runtime/runners/" + runtime, headers=BINDING_HEADER,
                                 json={"runner_id": runner_id, "expected": expected})
        self.assertEqual(result.status_code, 204, result.text)

    def _codex_action(self, action: str, **extra: str) -> dict:
        """관리 API를 통해 현재 Codex 실행기의 계정 상태나 동의 흐름 처리"""
        result = self.client.post(ACCOUNT_PATH, headers={"X-Office-Action": "runtime-codex-account"},
                                  json={"runner_id": "codex-local", "action": action, **extra})
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    def _profile(self, profile_id: str) -> dict:
        """실제 프로필 API에서 워커와 같은 준비 조건으로 표시된 상태 조회"""
        response = self.client.get("/api/runtime/profiles")
        self.assertEqual(response.status_code, 200, response.text)
        return next(item for item in response.json()["profiles"] if item["profile_id"] == profile_id)

    def _queue_fixture(self, runtime: str, *, automatic: bool = False) -> str:
        """승인 스냅샷을 사용하는 고정 샘플 명령을 기존 접수 API로 등록"""
        selection = {"mode": "automatic", "capability": "workspace_read"} if automatic else {
            "mode": "manual", "capability": "workspace_read", "profile_id": runtime + "-read",
        }
        return self._enqueue(project_id=runtime_ui.PROJECT_ID, instruction=f"poc:{runtime}-read", runtime=selection)

    def test_codex_consent_lifecycle_blocks_worker_but_reads_local_fixture(self) -> None:
        """동의 거절·취소·만료·재로그인과 안전한 로컬 읽기 및 실 실행 차단을 대조"""
        self.assertEqual(self._profile("codex-read")["subscription"]["connection"], "unregistered")
        self._bind("codex_cli", "codex-local")
        self.assertEqual(self._codex_action("start")["auth_url"], APPROVAL_URL)
        self.assertEqual(self._codex_action("cancel", login_id=str(uuid4()))["state"], "pending")
        self.assertEqual(self._codex_action("cancel", login_id=LOGIN_ID)["state"], "cancelled")
        self._codex_action("start")
        self.codex_completion = False
        self.assertEqual(self._codex_action("status")["state"], "denied")
        self._codex_action("start")
        with patch.object(self.codex_app, "LOGIN_SECONDS", 0):
            # 새 로그인 기한을 지난 상태로 만들고 정상 RPC 시간 제한 유지
            self._codex_action("cancel", login_id=LOGIN_ID)
            self._codex_action("start")
            self.assertEqual(self._codex_action("status")["state"], "expired")
        self._codex_action("start")
        self.codex_signed_in = self.codex_completion = True
        self.assertEqual(self._codex_action("status")["state"], "authenticated")
        self.assertEqual(self.client.get("/api/runtime/codex/models").json(), {
            "models": [{"model_id": "fixture-codex", "efforts": ["minimal"]}],
        })
        profile = self._profile("codex-read")
        self.assertEqual(profile["subscription"]["quota"], "available")
        self.assertEqual(profile["error_code"], "credits_not_blocked")

        task = self._queue_fixture("codex")
        with patch.object(self.codex, "execute", wraps=self.codex.execute) as execute:
            self.assertEqual(self._run(task), (task, "failed"))
            execute.assert_not_called()
        self.api_key.assert_not_called()

        runner = SubscriptionRunnerClient(token=CODEX_TOKEN, port=self.codex.server_port)
        request = RuntimeRequest(
            attempt=RuntimeAttempt(task_id=str(uuid4()), run_id=str(uuid4()), attempt_id=str(uuid4())),
            profile=RuntimeProfile(profile_id="codex-read", runtime="codex_cli"),
            instruction="poc:codex-read", permission_profile="read-only", workspace=self.workspace, deadline=int(time()) + 10,
        )
        result = runner.execute(request)
        self.assertEqual((result.status, result.summary), ("completed", self.fixture_text))
        self.assertEqual(runner.execute(request).error_code, "configuration")
        with self.assertRaisesRegex(RunnerRequestError, "invalid_request"):
            runner.execute(request.model_copy(update={"instruction": "허용되지 않은 경로 읽기"}))
        self.assertEqual(self._codex_action("logout")["state"], "login_required")
        self.assertFalse(self._profile("codex-read")["ready"])
        self._bind("codex_cli", None, "codex-local")
        self.assertEqual(self._profile("codex-read")["subscription"]["connection"], "unregistered")

    def test_antigravity_registration_restart_and_snapshot_run(self) -> None:
        """등록·수동 로그인 확인·재시작·자동 선택의 한 번 읽기와 결과 저장 검증"""
        self._bind("antigravity_cli", "agy-local")
        status_path = "/api/runtime/runners/antigravity/account?runner_id=agy-local"
        self.assertEqual(self.client.get(status_path).json(), {"status": "login_required"})
        self.agy_signed_in = True
        self.assertEqual(self.client.get(status_path).json(), {"status": "authenticated"})
        self.assertFalse(self._profile("antigravity-read")["ready"])
        self._restart_agy(confirmed=True)
        self.assertTrue(self._profile("antigravity-read")["ready"])
        saved = self.client.put("/api/runtime/profiles/antigravity-read/antigravity", headers={
            "X-Office-Action": "runtime-antigravity-update",
        }, json={"expected": {"model_id": "gemini-helium", "effort": "low"},
                 "selection": {"model_id": "gemini-helium", "effort": "high"}})
        self.assertEqual(saved.status_code, 200, saved.text)
        task = self._queue_fixture("antigravity", automatic=True)
        self.assertEqual(self._run(task), (task, "completed"))
        detail = self.client.get(f"/api/tasks/{task}").json()
        self.assertEqual(detail["result_markdown"], self.fixture_text)
        self.assertEqual(detail["runtime"]["profile_id"], "antigravity-read")
        prompts = [call.args[0] for call in self.cli.call_args_list if "-p" in call.args[0]]
        self.assertEqual(len(prompts), 1)
        self.assertEqual(prompts[0][prompts[0].index("--effort") + 1], "high")

        self.agy_signed_in = False
        self.assertEqual(self.client.get(status_path).json(), {"status": "login_required"})
        self.agy_signed_in = True
        self.assertFalse(self._profile("antigravity-read")["ready"])
        self._restart_agy(confirmed=True)
        self.assertTrue(self._profile("antigravity-read")["ready"])
        self._bind("antigravity_cli", None, "agy-local")
        self.assertEqual(self.client.get(status_path).status_code, 409)

    def test_antigravity_worker_cancels_attempt_and_blocks_after_exhaustion(self) -> None:
        """동일 시도 취소·한도 소진과 새 요청의 추론 및 API 대체 차단 검증"""
        self._bind("antigravity_cli", "agy-local")
        self.agy_signed_in = True
        self._restart_agy(confirmed=True)
        self.agy_execution = "cancel"
        task = self._queue_fixture("antigravity")
        runner = SubscriptionRunnerClient(token=AGY_TOKEN, port=self.agy.server_port)
        with ThreadPoolExecutor(max_workers=1) as executor:
            execution = executor.submit(self._run, task)
            self.assertTrue(self.agy_entered.wait(3))
            active = self.agy.active
            assert active is not None
            attempt = RuntimeAttempt(task_id=active.identity[0], run_id=active.identity[1], attempt_id=active.identity[2])
            with self.assertRaisesRegex(RunnerRequestError, "invalid_response"):
                runner.cancel(attempt.model_copy(update={"attempt_id": str(uuid4())}))
            runner.cancel(attempt)
            self.assertEqual(execution.result(timeout=5)[0], task)
        self.assertEqual(self.client.get(f"/api/tasks/{task}").json()["runtime"]["status"], "cancelled")

        self.agy_execution = "limit"
        task = self._queue_fixture("antigravity")
        with patch.object(self.agy, "cancel", wraps=self.agy.cancel) as cancel:
            self.assertEqual(self._run(task), (task, "failed"))
            cancel.assert_called_once()
            self.assertEqual(cancel.call_args.args[0][0], task)
        self.assertEqual(self.client.get(f"/api/tasks/{task}").json()["runtime"]["error_code"], "subscription_limit")
        profile = self._profile("antigravity-read")
        self.assertEqual(profile["subscription"]["quota"], "exhausted")
        self.assertGreater(profile["quota_reset_at"], int(time()))
        blocked = self._queue_fixture("antigravity")
        self.assertEqual(self._run(blocked), (blocked, "failed"))
        self.assertEqual(self.client.get(f"/api/tasks/{blocked}").json()["runtime"]["error_code"], "subscription_limit")
        self.assertEqual(sum("-p" in call.args[0] for call in self.cli.call_args_list), 2)
        self.api_key.assert_not_called()
