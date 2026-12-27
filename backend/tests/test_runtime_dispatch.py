"""수동·자동 프로필 분배와 기존 큐의 구독 비용·동시 실행 계약 검증"""

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from time import time
from unittest.mock import Mock, patch
from uuid import UUID

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from app.modules.agents.agent_settings import AgentRole, AgentSeat, AgentSettings
from app.infrastructure.llm.exaone import K_EXAONE_MODEL_ID
from app.modules.projects.repository_settings import AllowedRepository
from app.modules.providers.provider_settings import ModelReference, RoleModels
from app.modules.runtimes import runtime_profiles, subscription_client
from app.modules.runtimes.contracts import RuntimeResult, RuntimeSelection, RuntimeWorkspace, SubscriptionReadiness
from app.modules.runtimes.subscription_client import SubscriptionRunner
from app.modules.scheduling.scheduler_settings import SchedulerSettings
from app.modules.tasks import command_runner, runtime_execution
from app.modules.tasks.command_repository import SUBSCRIPTION_LEASE_PREFIX, requeue_expired_command_tasks
from app.modules.tasks.task_repository import insert_command_task
from app.workers import task_leases, unified_worker


BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT = AllowedRepository(project_id="example", repo_id=7, installation_id=1)
WORKSPACE = RuntimeWorkspace(workspace_id="approved-snapshot", snapshot_sha="a" * 40)


class RuntimeDispatchTests(unittest.TestCase):
    """임시 SQLite 큐를 통해 기존 API와 구독 실행 경계를 교차 검증"""

    @classmethod
    def setUpClass(cls) -> None:
        """Alembic 리비전으로 테스트 전용 큐 및 런타임 저장소 준비"""
        directory = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        url = f"sqlite:///{(directory / 'dispatch.sqlite3').as_posix()}"
        config = Config(str(BACKEND_DIR / "alembic.ini"))
        config.set_main_option("sqlalchemy.url", url)
        command.upgrade(config, "head")
        cls.engine = create_engine(url, connect_args={"autocommit": False})
        cls.addClassCleanup(cls.engine.dispose)

    def setUp(self) -> None:
        """테스트 엔진과 프로젝트 규칙을 연결하고 초기 작업 상태 초기화"""
        with self.engine.begin() as connection:
            for table in ("runtime_events", "runtime_runs", "task_status_history", "task_commands", "tasks"):
                connection.execute(text(f"DELETE FROM {table}"))
        for module in (command_runner, runtime_execution, task_leases):
            self.enterContext(patch.object(module, "engine", self.engine))
        settings = AgentSettings(roles=[AgentRole(
            role_id="developer", label="Developer", max_parallel_runs=2,
            seats=[AgentSeat(seat_id=f"office-lower-row-1-{side}", appearance=0) for side in ("left", "right")],
        )])
        self.enterContext(patch.object(runtime_execution, "load_agent_settings", return_value=settings))
        self.enterContext(patch.object(runtime_execution, "load_scheduler_settings", return_value=SchedulerSettings()))
        self.enterContext(patch.object(runtime_execution, "load_allowed_repositories", return_value={"example": PROJECT}))
        self.settings = runtime_profiles.RuntimeProfileSettings.model_validate({
            "profiles": {
                "codex-read": {"runtime": "codex_cli"},
                "antigravity-read": {
                    "runtime": "antigravity_cli", "antigravity": {"model_id": "gemini-helium", "effort": "low"},
                },
            },
            "projects": {"example": {
                "allowed_profiles": ["existing-api", "codex-read", "antigravity-read"],
                "automatic": {"text": "existing-api", "workspace_read": "codex-read"},
                "workspace": WORKSPACE.model_dump(),
            }},
        })
        self.enterContext(patch.object(runtime_profiles, "load_runtime_profiles", return_value=self.settings))
        self.api_key = self.enterContext(patch.object(runtime_execution, "provider_has_key", return_value=True))
        self.runner = Mock(spec=SubscriptionRunner)
        self.runner.readiness.side_effect = lambda profile: self._ready(profile.runtime)
        self.runner.execute.side_effect = lambda request: RuntimeResult(
            attempt=request.attempt, status="completed", summary="읽기 결과",
        )

    def _ready(self, runtime: str) -> SubscriptionReadiness:
        """실계정 호출 없이 공급자별 신선한 구독 포함량 응답 생성"""
        return SubscriptionReadiness(ready=True, auth_mode="chatgpt" if runtime == "codex_cli" else "google",
                                     paid_subscription=True, credits_blocked=True,
                                     included_quota_available=True, checked_at=int(time()))

    def _queue(self, repo_id: int | None = PROJECT.repo_id) -> UUID:
        """기존 명령 큐에 직접 명령을 추가하고 배정할 UUID 반환"""
        with self.engine.begin() as connection:
            return UUID(insert_command_task(connection, role_id="developer", routing_mode="direct",
                                            instruction="승인된 자료의 요약", target_repo_id=repo_id, permission_mode="B"))

    def _execute(self, task_id: UUID, profile_id: str | None = None):
        """테스트 CLI 실행기에 읽기 전용 작업을 수동 또는 자동으로 배정"""
        mode = RuntimeSelection(mode="manual", profile_id=profile_id) if profile_id else RuntimeSelection(mode="automatic")
        return runtime_execution.run_runtime_command_task(task_id, selection=mode, capability="workspace_read", runner=self.runner)

    def _state(self, task_id: UUID):
        """기존 작업 상태와 실행 시도 상태를 한 조회에서 대조"""
        with self.engine.connect() as connection:
            return connection.execute(text("""
                SELECT tasks.status, tasks.error_code, tasks.result_markdown, run.profile_id,
                    run.status AS runtime_status, run.attempt_number, run.quota_reset_at
                FROM tasks LEFT JOIN runtime_runs AS run USING(task_id) WHERE tasks.task_id = :task_id
            """), {"task_id": str(task_id)}).mappings().one()

    def test_manual_profile_overrides_project_rule_and_does_not_retry(self) -> None:
        """자동 Codex보다 직접 선택된 Antigravity를 사용하고 키 조회·중복 실행 차단"""
        task_id = self._queue()
        self.assertEqual(self._execute(task_id, "antigravity-read"), (str(task_id), "completed"))
        self.assertEqual(self.runner.execute.call_args.args[0].workspace, WORKSPACE)
        self.assertEqual(self._state(task_id)["profile_id"], "antigravity-read")
        self.assertEqual(self._state(task_id)["result_markdown"], "읽기 결과")
        self.assertIsNone(self._execute(task_id, "antigravity-read"))
        self.runner.execute.assert_called_once()
        self.api_key.assert_not_called()

    def test_automatic_rule_must_match_project_and_capability(self) -> None:
        """프로젝트 미지정과 기능 불일치에서 모델을 호출하지 않고 선택 거절"""
        with self.assertRaises(runtime_profiles.RuntimeProfileError):
            self._execute(self._queue(None))
        with self.assertRaises(runtime_profiles.RuntimeProfileError):
            self._execute(self._queue(), "existing-api")
        self.runner.execute.assert_not_called()
        self.api_key.assert_not_called()

    def test_unconfirmed_credit_or_quota_never_executes(self) -> None:
        """추가 크레딧, 인증 모드, 유료 구독, 포함량 확인 실패를 구별"""
        for update, code in (
            ({"credits_blocked": False}, "credits_not_blocked"),
            ({"auth_mode": "api_key"}, "authentication"),
            ({"account_state": "expired"}, "authentication"),
            ({"account_state": "pending"}, "authentication"),
            ({"paid_subscription": False}, "authentication"),
            ({"included_quota_available": None}, "configuration"),
            ({"included_quota_available": False}, "subscription_limit"),
        ):
            with self.subTest(code=code, update=update):
                self.runner.readiness.side_effect = None
                self.runner.readiness.return_value = self._ready("codex_cli").model_copy(update=update)
                task_id = self._queue()
                self.assertEqual(self._execute(task_id), (str(task_id), "failed"))
                self.assertEqual(self._state(task_id)["error_code"], code)
        self.runner.execute.assert_not_called()
        self.api_key.assert_not_called()

    def test_unconnected_subscription_stops_without_api_fallback(self) -> None:
        """실제 구독 실행기가 연결되지 않았으면 큐에 실패를 기록하고 API를 호출하지 않음"""
        task_id = self._queue()
        with patch.object(runtime_execution, "configured_subscription_runner", return_value=None):
            result = runtime_execution.run_runtime_command_task(
                task_id, selection=RuntimeSelection(mode="automatic"), capability="workspace_read",
            )
        self.assertEqual(result, (str(task_id), "failed"))
        self.assertEqual(self._state(task_id)["error_code"], "configuration")
        self.api_key.assert_not_called()

    def test_response_for_other_attempt_is_discarded_and_cancelled(self) -> None:
        """실행기 응답의 시도가 현재 임대와 다르면 결과 저장 없이 원래 시도 종료"""
        def wrong_result(request):
            """승인된 시도와 일치하지 않는 응답 구성"""
            attempt = request.attempt.model_copy(update={"attempt_id": "00000000-0000-0000-0000-000000000001"})
            return RuntimeResult(attempt=attempt, status="completed", summary="다른 시도 결과")

        self.runner.execute.side_effect = wrong_result
        task_id = self._queue()
        self.assertEqual(self._execute(task_id), (str(task_id), "failed"))
        self.runner.cancel.assert_called_once_with(self.runner.execute.call_args.args[0].attempt)
        self.assertEqual(self._state(task_id)["error_code"], "invalid_response")
        self.assertIsNone(self._state(task_id)["result_markdown"])

    def test_exhaustion_stops_attempt_and_rejects_stale_positive_readiness(self) -> None:
        """한도 소진 시 종료 요청 후 이전 포함량 확인으로 새 작업 실행 금지"""
        reset_at = int(time()) + 600
        self.runner.execute.side_effect = lambda request: RuntimeResult(
            attempt=request.attempt, status="cancelled", error_code="subscription_limit", quota_reset_at=reset_at,
        )
        task_id = self._queue()
        self.assertEqual(self._execute(task_id), (str(task_id), "failed"))
        self.runner.cancel.assert_called_once_with(self.runner.execute.call_args.args[0].attempt)
        self.assertEqual(self._state(task_id)["error_code"], "subscription_limit")

        self.runner.readiness.side_effect = None
        self.runner.readiness.return_value = self._ready("codex_cli").model_copy(update={"checked_at": int(time()) - 20})
        next_task = self._queue()
        with patch.object(subscription_client, "time", return_value=self.runner.readiness.return_value.checked_at):
            self.assertEqual(self._execute(next_task), (str(next_task), "failed"))
        self.assertEqual(self._state(next_task)["error_code"], "subscription_limit")
        self.assertEqual(self._state(next_task)["quota_reset_at"], reset_at)
        self.runner.execute.assert_called_once()
        self.api_key.assert_not_called()

    def test_shared_cli_slot_and_expired_cli_not_requeued_to_api(self) -> None:
        """다른 CLI가 이미 실행 중이면 점유하지 않고 만료된 CLI를 기본 레인에 재등록하지 않음"""
        active_task = self._queue()
        next_task = self._queue()
        with self.engine.begin() as connection:
            connection.execute(text("""
                UPDATE tasks SET status = 'running', lease_token = 'fixture-lease',
                    lease_expires_at = unixepoch() + 60, lease_model = :model
                WHERE task_id = :task_id
            """), {"task_id": str(active_task), "model": f"{SUBSCRIPTION_LEASE_PREFIX}antigravity_cli"})
        self.assertIsNone(self._execute(next_task))
        self.assertEqual(self._state(next_task)["status"], "queued")
        self.runner.readiness.assert_not_called()
        with self.engine.begin() as connection:
            connection.execute(text("UPDATE tasks SET lease_expires_at = 0 WHERE task_id = :task_id"),
                               {"task_id": str(active_task)})
            requeue_expired_command_tasks(connection, "developer")
        self.assertEqual(self._state(active_task)["status"], "running")

    def test_text_uses_existing_models_for_all_four_providers(self) -> None:
        """API 분기는 기존 주 모델과 공급자 호출을 재사용하고 CLI는 확인하지 않음"""
        provider_models = {
            "nvidia": "test/model", "openai": "gpt-5", "gemini": "gemini-test", "exaone": K_EXAONE_MODEL_ID,
        }
        for provider, model in provider_models.items():
            with self.subTest(provider=provider):
                models = RoleModels(primary=ModelReference(provider=provider, model_id=model))
                with (
                    patch.object(runtime_profiles, "resolve_role_models", return_value=models),
                    patch.object(command_runner, "complete_model_text", return_value="API 결과") as complete,
                    patch.object(command_runner, "run_web_search_pipeline", return_value=Mock(
                        trace=None, prompt_block="", sources_markdown="",
                    )),
                ):
                    task_id = self._queue()
                    result = runtime_execution.run_runtime_command_task(
                        task_id, selection=RuntimeSelection(mode="automatic"), capability="text", runner=self.runner,
                    )
                    self.assertEqual(result, (str(task_id), "completed"))
                    self.api_key.assert_called_with(provider)
                    self.assertEqual(complete.call_args.args[:2], (provider, models.primary.model_id))
                    self.assertEqual(self._state(task_id)["result_markdown"], "API 결과")
        self.runner.readiness.assert_not_called()
        self.runner.execute.assert_not_called()

    def test_cli_entry_calls_authenticated_runner_in_order(self) -> None:
        """명시적 워커 명령으로 실제 루프백 준비 상태와 실행 요청 형식 검증"""
        requests = []
        token = "p" * 32
        fixture = self

        class FakeRunnerHandler(BaseHTTPRequestHandler):
            """공급자 없이 P2-02 Runner HTTP 계약만 응답하는 로컬 fixture"""

            def do_POST(self) -> None:
                """준비 상태와 시도가 일치하는 읽기 결과 반환"""
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                requests.append((self.path, self.headers["Authorization"], body))
                if self.path == "/internal/runtime/status":
                    result = {"runtime": "codex_cli", "account_status": "unknown"}
                elif self.path == "/internal/runtime/readiness":
                    result = fixture._ready(body["runtime"]).model_dump()
                else:
                    result = {"attempt": body["attempt"], "status": "completed", "summary": "루프백 자료"}
                output = json.dumps(result).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(output)))
                self.end_headers()
                self.wfile.write(output)

            def log_message(self, format: str, *args: object) -> None:
                """테스트 요청의 HTTP 로그 출력 제외"""

        server = HTTPServer(("127.0.0.1", 0), FakeRunnerHandler)
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        task_id = self._queue()
        args = ["worker", "--runtime-task-id", str(task_id), "--runtime-auto", "--runtime-capability", "workspace_read"]
        with (
            patch.object(sys, "argv", args),
            patch.dict(os.environ, {"AGENT_SERVER_RUNTIME_PORT": str(server.server_port), "AGENT_SERVER_RUNTIME_TOKEN": token}),
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(unified_worker.main(), 0)
        self.assertEqual([path for path, _, _ in requests], ["/internal/runtime/readiness", "/internal/runtime/execute"])
        self.assertEqual([header for _, header, _ in requests], [f"Bearer {token}", f"Bearer {token}"])
        execution_request = requests[-1][2]
        self.assertEqual(execution_request["workspace"], WORKSPACE.model_dump())
        self.assertNotIn("lease_token", execution_request)
        self.assertEqual(self._state(task_id)["result_markdown"], "루프백 자료")
        self.assertNotIn("antigravity", execution_request["profile"])

        requests.clear()
        antigravity_task = self._queue()
        args = ["worker", "--runtime-task-id", str(antigravity_task), "--runtime-profile", "antigravity-read",
                "--runtime-capability", "workspace_read"]
        with (
            patch.object(sys, "argv", args),
            patch.dict(os.environ, {"AGENT_SERVER_RUNTIME_PORT": str(server.server_port), "AGENT_SERVER_RUNTIME_TOKEN": token}),
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(unified_worker.main(), 0)
        self.assertEqual(requests[0][2]["antigravity"], {"model_id": "gemini-helium", "effort": "low"})
        self.assertEqual(requests[0][2], requests[1][2]["profile"])
        self.assertEqual(self._state(antigravity_task)["result_markdown"], "루프백 자료")

        requests.clear()
        self.settings.runners["codex-registered"] = runtime_profiles.RuntimeRunnerDefinition(runtime="codex_cli", port=server.server_port)
        self.settings.runner_bindings["codex_cli"] = "codex-registered"
        registered_task = self._queue()
        args = ["worker", "--runtime-task-id", str(registered_task), "--runtime-profile", "codex-read", "--runtime-capability", "workspace_read"]
        with (
            patch.object(sys, "argv", args),
            patch.object(runtime_execution, "load_runtime_profiles", return_value=self.settings),
            patch.dict(os.environ, {"AGENT_SERVER_RUNNER_CODEX_REGISTERED_TOKEN": token, "AGENT_SERVER_RUNTIME_PORT": "1"}),
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(unified_worker.main(), 0)
        self.assertEqual([path for path, _, _ in requests], [
            "/internal/runtime/status", "/internal/runtime/readiness", "/internal/runtime/execute",
        ])
        self.assertEqual(requests[0][2], {"check_account": False})
        self.assertTrue(all(header == f"Bearer {token}" for _, header, _ in requests))
        self.assertEqual(self._state(registered_task)["result_markdown"], "루프백 자료")
