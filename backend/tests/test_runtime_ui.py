"""런타임 선택·준비 상태 API에서 통합 워커와 작업 상세까지의 회귀 검증"""

import json
import tempfile
import unittest
from pathlib import Path
from time import time
from unittest.mock import Mock, patch
from uuid import uuid4

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import create_engine, event, text

from app.core import database
from app.main import app
from app.modules.agents.agent_settings import AgentRole, AgentSeat, AgentSettings
from app.modules.auth.github_auth import GitHubSession, require_github_session
from app.modules.orchestration import plan_repository
from app.modules.orchestration.handoff_repository import publish_step_handoffs, read_plan_snapshot, read_step_handoffs
from app.modules.projects.repository_settings import AllowedRepository
from app.modules.providers.provider_settings import ModelReference, RoleModels
from app.modules.runtimes import runtime_profiles, runtime_router
from app.modules.runtimes.contracts import RuntimeProfile, RuntimeResult, SubscriptionReadiness
from app.modules.runtimes.runtime_repository import get_runtime_run
from app.modules.runtimes.subscription_client import SubscriptionRunner
from app.modules.scheduling.scheduler_settings import SchedulerSettings
from app.modules.tasks import command_outcome, command_runner, runtime_execution, service, task_repository, tasks_router
from app.workers import task_leases, unified_dispatch


BACKEND_DIR = Path(__file__).resolve().parents[1]
RESET_AT = 1_900_000_000
PROJECT_ID = "demo"
PROJECT = AllowedRepository(project_id=PROJECT_ID, repo_id=7, installation_id=1)
COMMAND_HEADERS = {"X-Office-Action": "task-command-create"}
PLAN_HEADERS = {"X-Office-Action": "task-plan-create"}
AUTOMATIC_PLAN = {"mode": "automatic", "capability": "text"}
PLAN_STEPS = [
    {"step_key": "read", "role_id": "developer", "instruction": "승인 샘플 읽기", "capability": "workspace_read"},
    {"step_key": "notes", "role_id": "developer", "instruction": "요약 작성", "depends_on": ["read"]},
    {"step_key": "final", "role_id": "developer", "instruction": "최종 정리", "depends_on": ["read", "notes"]},
]


class RuntimeScreenFixture(unittest.TestCase):
    """격리 DB와 모의 공급자만 사용해 공개 API 및 실제 통합 큐 검증"""

    def setUp(self) -> None:
        """임시 큐, 테스트 로그인, 프로젝트 두 개와 내부 실행기 준비"""
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        url = f"sqlite:///{(root / 'runtime.sqlite3').as_posix()}"
        config = Config(str(BACKEND_DIR / "alembic.ini"))
        config.set_main_option("sqlalchemy.url", url)
        command.upgrade(config, "head")
        self.engine = create_engine(url, connect_args={"autocommit": False})
        self.addCleanup(self.engine.dispose)
        event.listen(self.engine, "connect", database.enable_foreign_keys)
        for module in (database, plan_repository, task_repository, command_runner, runtime_execution, task_leases):
            self.enterContext(patch.object(module, "engine", self.engine))

        agents = AgentSettings(roles=[
            AgentRole(role_id="developer", label="Developer", max_parallel_runs=1, seats=[AgentSeat(
                seat_id="office-lower-row-1-left", appearance=0,
            )]),
            AgentRole(role_id="pm", label="PM", max_parallel_runs=1, seats=[AgentSeat(
                seat_id="office-upper-row-1-left", appearance=0,
            )]),
            AgentRole(role_id="qa", label="QA", max_parallel_runs=1, seats=[AgentSeat(
                seat_id="project-room-top-left", appearance=3,
            )]),
        ])
        self.agents = agents
        for module in (unified_dispatch, command_runner, runtime_execution, runtime_router, service, tasks_router):
            self.enterContext(patch.object(module, "load_agent_settings", return_value=agents))
        for module in (command_runner, runtime_execution):
            self.enterContext(patch.object(module, "load_scheduler_settings", return_value=SchedulerSettings()))
        for module in (runtime_execution, plan_repository):
            self.enterContext(patch.object(module, "load_allowed_repositories", return_value={PROJECT_ID: PROJECT}))
        self.settings = runtime_profiles.RuntimeProfileSettings.model_validate({
            "profiles": {
                "codex-read": {"runtime": "codex_cli"},
                "antigravity-read": {
                    "runtime": "antigravity_cli", "antigravity": {"model_id": "gemini-helium", "effort": "low"},
                },
            },
            "projects": {
                PROJECT_ID: {
                    "allowed_profiles": ["existing-api", "codex-read", "antigravity-read"],
                    "automatic": {"text": "existing-api", "workspace_read": "codex-read"},
                    "workspace": {"workspace_id": "approved", "snapshot_sha": "a" * 40},
                },
                "private": {"allowed_profiles": ["existing-api"], "automatic": {"text": "existing-api"}},
            },
        })
        self._configure_runtime_boundary(root)
        models = RoleModels(primary=ModelReference(provider="nvidia", model_id="test-model", max_tokens=256))
        for module in (command_runner, runtime_profiles, runtime_router):
            self.enterContext(patch.object(module, "resolve_role_models", return_value=models))
        self.enterContext(patch.object(runtime_router, "provider_has_key", return_value=True))
        self.api_key = self.enterContext(patch.object(runtime_execution, "provider_has_key", return_value=True))
        self.catalog_permissions = self.enterContext(
            patch.object(runtime_router, "get_reviewable_repositories", return_value={PROJECT_ID: PROJECT}),
        )
        self.command_permissions = self.enterContext(
            patch.object(tasks_router, "get_reviewable_repositories", return_value={PROJECT_ID: PROJECT}),
        )
        self.enterContext(patch.object(app, "dependency_overrides", {require_github_session: self._session}))
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.worker = unified_dispatch.UnifiedTaskClaimer(roles=["developer"], include_reviews=False)

    def _configure_runtime_boundary(self, _root: Path) -> None:
        """UI·PM 회귀에 사용하는 런타임 설정과 구독 실행기의 테스트 대역 구성"""
        self.rules = Mock(return_value=self.settings)
        for module in (runtime_profiles, runtime_router, service, plan_repository, runtime_execution):
            self.enterContext(patch.object(module, "load_runtime_profiles", self.rules))
        self.runner = Mock(spec=SubscriptionRunner)
        self.runner.readiness.side_effect = self._readiness
        self.runner.execute.side_effect = lambda request: RuntimeResult(
            attempt=request.attempt, status="completed", summary="승인 자료 요약",
        )
        for module in (runtime_router, runtime_execution):
            self.enterContext(patch.object(module, "configured_subscription_runner", return_value=self.runner))

    def _session(self) -> GitHubSession:
        """네트워크나 인증 파일을 읽지 않는 테스트 관리자 세션 반환"""
        return GitHubSession("test-session", "test-token", "test-user", time() + 60)

    def _readiness(self, profile: RuntimeProfile) -> SubscriptionReadiness:
        """프로필 종류에 맞는 유료 구독의 구조화된 준비 응답"""
        return SubscriptionReadiness(
            ready=True, auth_mode="chatgpt" if profile.runtime == "codex_cli" else "google",
            paid_subscription=True, credits_blocked=True, included_quota_available=True, checked_at=int(time()),
        )

    def _request(self, **fields: object) -> Response:
        """개발자 직접 명령에 런타임·프로젝트 입력을 추가해 접수"""
        data = {"role_id": "developer", "instruction": "승인된 자료를 요약", **fields}
        return self.client.post("/api/tasks/commands", headers=COMMAND_HEADERS, json=data)

    def _enqueue(self, **fields: object) -> str:
        """접수된 작업 ID를 반환하고 예상치 못한 등록 실패 감지"""
        response = self._request(**fields)
        self.assertEqual(response.status_code, 202, response.text)
        return response.json()["task_id"]

    def _run(self, expected_task_id: str) -> tuple[str, str]:
        """선택한 명령이 통합 큐에서 런타임 계약으로만 점유되는지 검증"""
        claimed = self.worker.claim_next()
        assert claimed is not None
        self.assertEqual((claimed.kind, claimed.task_id), ("runtime", expected_task_id))
        return unified_dispatch.execute_claimed_unified_task(claimed)

    def _enqueue_pm(self) -> str:
        """자동 모드로 테스트 프로젝트의 고정 스냅샷 PM 작업 접수"""
        return self._enqueue(
            role_id="pm", routing_mode="orchestrated", project_id=PROJECT_ID, runtime=AUTOMATIC_PLAN, web_search_mode="off",
        )

    def _attach_pm(self, parent: str, steps: list[dict] = PLAN_STEPS) -> list[str]:
        """계획 API를 사용해 실행 순서대로 하위 작업 ID 조회"""
        response = self.client.post(f"/api/tasks/{parent}/plan", headers=PLAN_HEADERS, json={"steps": steps})
        self.assertEqual(response.status_code, 201, response.text)
        return [step["task_id"] for step in response.json()]


class RuntimeScreenTests(RuntimeScreenFixture):
    """명령 화면과 런타임 선택 및 PM 계획의 기존 실행 경로 검증"""

    def test_pending_task_does_not_use_replacement_runner(self) -> None:
        """등록 변경으로 이미 접수한 작업이 다른 실행기 또는 계정으로 이동하는 상황 차단"""
        self.settings.runners.update({
            "original": runtime_profiles.RuntimeRunnerDefinition(runtime="codex_cli", port=8081),
            "replacement": runtime_profiles.RuntimeRunnerDefinition(runtime="codex_cli", port=8082),
        })
        self.settings.runner_bindings["codex_cli"] = "original"
        task_id = self._enqueue(project_id=PROJECT_ID, runtime={"mode": "automatic", "capability": "workspace_read"})
        self.settings.runner_bindings["codex_cli"] = "replacement"
        self.assertEqual(self._run(task_id), (task_id, "failed"))
        self.assertEqual(self.client.get(f"/api/tasks/{task_id}").json()["runtime"]["error_code"], "configuration")
        self.runner.readiness.assert_not_called()
        self.runner.execute.assert_not_called()

    def test_pm_automatic_handoffs_preserve_snapshot_and_freeze_results(self) -> None:
        """자동 PM 계획, CLI·API 분기, 여러 선행 인계와 완료 산출물 불변성 검증"""
        parent = self._enqueue_pm()
        with patch.object(command_runner, "complete_model_text", return_value=json.dumps({"steps": PLAN_STEPS})) as planner:
            self.assertEqual(command_runner.run_next_command_task(role_id="pm"), (parent, "waiting_children"))
            self.assertIn("capability", planner.call_args.kwargs["messages"][0]["content"])
        plan = self.client.get(f"/api/tasks/{parent}/plan").json()
        read, notes, final = [step["task_id"] for step in plan]
        self.assertEqual([step["status"] for step in plan], ["queued", "waiting_dependencies", "waiting_dependencies"])
        self.assertEqual(self.client.get(f"/api/tasks/{read}").json()["runtime"]["profile_id"], "codex-read")
        self.assertEqual(self.client.get(f"/api/tasks/{notes}").json()["runtime"]["profile_id"], "existing-api")
        self.assertIsNone(command_runner.claim_next_command_execution(role_id="developer"))
        self.assertEqual(self._run(read), (read, "completed"))
        cli = self.runner.execute.call_args.args[0]
        self.assertEqual((cli.workspace.snapshot_sha, cli.permission_profile), ("a" * 40, "read-only"))
        with self.engine.begin() as connection:
            received, = read_step_handoffs(connection, parent, notes)
            self.assertEqual(received.attempt_id, cli.attempt.attempt_id)
            self.assertEqual(received.snapshot.workspace, cli.workspace)
            self.assertEqual((received.from_task_id, received.to_task_id, received.schema_version), (read, notes, 1))
            completed = get_runtime_run(connection, received.run_id)
            assert completed is not None
            publish_step_handoffs(connection, parent, completed, "중복 인계 내용")
            self.assertEqual(read_step_handoffs(connection, parent, notes), (received,))
            with self.assertRaisesRegex(ValueError, "완료 시도"):
                publish_step_handoffs(connection, parent, completed.model_copy(update={"attempt_id": str(uuid4())}), "다른 시도")
            plan_repository.advance_task_plan(connection, parent)
            connection.execute(text("UPDATE tasks SET result_markdown = '변경된 작업 표시' WHERE task_id = :task_id"), {"task_id": read})
        self.assertEqual(self.client.get(f"/api/tasks/{final}").json()["status"], "waiting_dependencies")
        with patch.object(command_runner, "complete_model_text", side_effect=["불변 메모", "최종 결과"]) as api:
            self.assertEqual(self._run(notes), (notes, "completed"))
            self.assertEqual(self._run(final), (final, "completed"))
        inputs = json.loads(api.call_args.args[2][-1]["content"])
        self.assertEqual(inputs["prerequisite_results"], ["승인 자료 요약", "불변 메모"])
        with self.engine.begin() as connection:
            plan_repository.advance_task_plan(connection, parent)
            self.assertEqual(len(read_step_handoffs(connection, parent, final)), 2)
            self.assertEqual(connection.execute(text("SELECT count(*) FROM pm_task_handoffs")).scalar(), 3)
        self.assertEqual(self.client.get(f"/api/tasks/{parent}").json()["status"], "completed")
        self.runner.execute.assert_called_once()

    def test_pm_completion_and_handoffs_rollback_together(self) -> None:
        """인계 이후 실패 시 런타임·산출물·후속 대기가 함께 복구되고 다른 시도는 거절"""
        parent = self._enqueue_pm()
        source, successor = self._attach_pm(parent, PLAN_STEPS[:2])
        claimed = runtime_execution.claim_next_runtime_command("developer")
        assert claimed is not None
        self.assertEqual(claimed.task.task_id, source)
        with patch.object(command_outcome, "advance_task_plan", side_effect=RuntimeError("인계 후 시험 실패")):
            with self.assertRaisesRegex(RuntimeError, "시험 실패"):
                runtime_execution.execute_claimed_runtime_command(claimed)
        with self.engine.begin() as connection:
            self.assertEqual(connection.execute(text("SELECT count(*) FROM pm_step_artifacts")).scalar(), 0)
            self.assertEqual(read_step_handoffs(connection, parent, successor), ())
            with self.assertRaisesRegex(ValueError, "완료 시도"):
                publish_step_handoffs(connection, parent, claimed.run.model_copy(update={"attempt_id": str(uuid4())}), "다른 시도")
            plan_repository.advance_task_plan(connection, parent)
        self.assertEqual(self.client.get(f"/api/tasks/{source}").json()["runtime"]["status"], "running")
        self.assertEqual(self.client.get(f"/api/tasks/{successor}").json()["status"], "waiting_dependencies")
        self.assertIsNone(runtime_execution.claim_next_runtime_command("developer"))

    def test_pm_snapshot_or_project_change_blocks_automatic_execution(self) -> None:
        """프로젝트 접근과 고정 스냅샷이 변경되면 등록 및 후속 실행 차단"""
        self.assertEqual(self._request(role_id="pm", routing_mode="orchestrated", runtime=AUTOMATIC_PLAN).status_code, 422)
        parent = self._enqueue_pm()
        self.command_permissions.return_value = {}
        response = self.client.post(f"/api/tasks/{parent}/plan", headers=PLAN_HEADERS, json={"steps": PLAN_STEPS})
        self.assertEqual(response.status_code, 403)
        self.command_permissions.return_value = {PROJECT_ID: PROJECT}
        changed = self.settings.model_copy(deep=True)
        rules = changed.projects[PROJECT_ID]
        changed.projects[PROJECT_ID] = rules.model_copy(update={"workspace": rules.workspace.model_copy(update={"snapshot_sha": "b" * 40})})
        self.rules.return_value = changed
        response = self.client.post(f"/api/tasks/{parent}/plan", headers=PLAN_HEADERS, json={"steps": PLAN_STEPS})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.client.get(f"/api/tasks/{parent}").json()["status"], "queued")
        self.rules.return_value = self.settings
        read, notes = self._attach_pm(parent, PLAN_STEPS[:2])
        self.rules.return_value = changed
        self.assertEqual(self._run(read), (read, "failed"))
        self.assertEqual(self.client.get(f"/api/tasks/{notes}").json()["status"], "blocked")
        with self.engine.connect() as connection:
            self.assertEqual(read_plan_snapshot(connection, parent).snapshot_sha, "a" * 40)
            self.assertEqual(read_step_handoffs(connection, parent, notes), ())
        self.runner.execute.assert_not_called()

    def test_openapi_session_and_project_filter(self) -> None:
        """로그인, 역할 유효성, 승인 프로젝트 반환 및 기존 요청 선택 필드 호환"""
        spec = self.client.get("/openapi.json").json()
        self.assertIn("/api/runtime/profiles", spec["paths"])
        schema = spec["components"]["schemas"]["CommandRequest"]
        self.assertIn("runtime", schema["properties"])
        self.assertNotIn("runtime", schema["required"])
        with patch.object(app, "dependency_overrides", {}):
            self.assertEqual(self.client.get("/api/runtime/profiles").status_code, 401)

        self.runner.readiness.side_effect = lambda profile: self._readiness(profile).model_copy(
            update={"included_quota_available": False, "quota_reset_at": RESET_AT},
        )
        overview = self.client.get("/api/runtime/profiles").json()
        self.catalog_permissions.assert_not_called()
        self.assertEqual(overview["projects"], [])
        self.assertIsNone(overview["profiles"][0]["ready"])
        cli = next(item for item in overview["profiles"] if item["runtime"] == "codex_cli")
        self.assertEqual((cli["error_code"], cli["quota_reset_at"]), ("subscription_limit", RESET_AT))
        self.assertNotIn("auth_mode", cli)
        catalog = self.client.get("/api/runtime/profiles?role_id=developer").json()
        self.assertEqual([item["project_id"] for item in catalog["projects"]], [PROJECT_ID])
        self.assertNotIn("workspace", catalog["projects"][0])
        self.assertTrue(catalog["profiles"][0]["ready"])
        self.assertEqual(self.client.get("/api/runtime/profiles?role_id=other").status_code, 422)

    def test_profile_displays_account_quota_and_cost_as_independent_checks(self) -> None:
        """개인 계정의 소진 정보와 비용 차단 미확인을 함께 표시하고 API 프로필 계약 유지"""
        def quota_exhausted(profile: RuntimeProfile) -> SubscriptionReadiness:
            """Codex의 실제 응답과 같은 별도 비용 차단·포함량 근거 구성"""
            return self._readiness(profile).model_copy(update={
                "account_state": "authenticated", "ready": False, "credits_blocked": False,
                "error_code": "credits_not_blocked", "included_quota_available": False, "quota_reset_at": RESET_AT,
            })

        self.runner.readiness.side_effect = quota_exhausted
        response = self.client.get("/api/runtime/profiles")
        self.assertEqual(response.headers["cache-control"], "no-store")
        profiles = {item["profile_id"]: item for item in response.json()["profiles"]}
        cli = profiles["codex-read"]
        self.assertFalse(cli["ready"])
        self.assertEqual(cli["error_code"], "credits_not_blocked")
        self.assertEqual(cli["quota_reset_at"], RESET_AT)
        self.assertEqual(cli["subscription"], {
            "connection": "connected", "account": "authenticated", "paid_plan_verified": True,
            "credits_blocked": False, "quota": "exhausted",
        })
        self.assertNotIn("subscription", profiles["existing-api"])
        self.runner.execute.assert_not_called()

    def test_automatic_read_and_manual_override_through_unified_worker(self) -> None:
        """선택 확정, 직접 선택 우선 적용과 읽기 결과·기존 SSE 이력 검증"""
        for runtime, expected in (
            ({"mode": "automatic", "capability": "workspace_read"}, "codex-read"),
            ({"mode": "manual", "profile_id": "antigravity-read", "capability": "workspace_read"}, "antigravity-read"),
        ):
            with self.subTest(runtime=runtime):
                task_id = self._enqueue(project_id=PROJECT_ID, runtime=runtime)
                queued = self.client.get(f"/api/tasks/{task_id}").json()["runtime"]
                self.assertEqual((queued["mode"], queued["profile_id"], queued["status"]),
                                 (runtime["mode"], expected, "queued"))
                self.assertIsNone(command_runner.claim_next_command_execution(role_id="developer"))
                self.assertEqual(self._run(task_id), (task_id, "completed"))
                request = self.runner.execute.call_args.args[0]
                self.assertEqual(request.profile.profile_id, expected)
                self.assertEqual(request.permission_profile, "read-only")
                detail = self.client.get(f"/api/tasks/{task_id}").json()
                self.assertEqual(detail["result_markdown"], "승인 자료 요약")
                self.assertEqual(detail["runtime"]["status"], "completed")
                with self.engine.connect() as connection:
                    history = connection.execute(text("""
                        SELECT status FROM task_status_history WHERE task_id = :task_id ORDER BY id
                    """), {"task_id": task_id}).scalars().all()
                self.assertEqual(history, ["queued", "running", "completed"])
        self.api_key.assert_not_called()

    def test_projectless_manual_api_respects_existing_token_limit(self) -> None:
        """기존 API 프로필이 역할 모델의 토큰 한도와 API 실행기를 재사용하는지 확인"""
        task_id = self._enqueue(
            runtime={"mode": "manual", "profile_id": "existing-api", "capability": "text"}, web_search_mode="off",
        )
        with patch.object(command_runner, "complete_model_text", return_value="API 요약") as complete:
            self.assertEqual(self._run(task_id), (task_id, "completed"))
        self.assertEqual(complete.call_args.kwargs["max_tokens"], 256)
        detail = self.client.get(f"/api/tasks/{task_id}").json()
        self.assertEqual(detail["runtime"]["runtime"], "api")
        self.assertNotIn("workspace_project_id", detail)
        self.runner.readiness.assert_not_called()

    def test_policy_change_and_quota_reset_preserve_failure_without_rerouting(self) -> None:
        """프로필 변경 거절 및 런타임이 알려준 한도 일정의 작업 상세 반영"""
        first = self._enqueue(project_id=PROJECT_ID, runtime={"mode": "automatic", "capability": "workspace_read"})
        new_policy = self.settings.model_copy(deep=True)
        new_policy.projects[PROJECT_ID].automatic["workspace_read"] = "antigravity-read"
        self.rules.return_value = new_policy
        self.assertEqual(self._run(first), (first, "failed"))
        self.runner.execute.assert_not_called()
        stale = self.client.get(f"/api/tasks/{first}").json()["runtime"]
        self.assertEqual((stale["profile_id"], stale["error_code"]), ("codex-read", "configuration"))

        second = self._enqueue(project_id=PROJECT_ID, runtime={"mode": "automatic", "capability": "workspace_read"})
        self.runner.execute.side_effect = lambda request: RuntimeResult(
            attempt=request.attempt, status="cancelled", error_code="subscription_limit", quota_reset_at=RESET_AT,
        )
        self.assertEqual(self._run(second), (second, "failed"))
        reset = self.client.get(f"/api/tasks/{second}").json()["runtime"]
        self.assertEqual((reset["profile_id"], reset["error_code"], reset["quota_reset_at"]),
                         ("antigravity-read", "subscription_limit", RESET_AT))
        self.runner.cancel.assert_called_once()
        self.api_key.assert_not_called()

    def test_work_is_blocked_when_antigravity_effort_changes_after_enqueue(self) -> None:
        """같은 프로필의 추론 강도가 바뀌어도 이미 접수한 명령은 다른 값으로 실행하지 않음"""
        task_id = self._enqueue(project_id=PROJECT_ID, runtime={
            "mode": "manual", "profile_id": "antigravity-read", "capability": "workspace_read",
        })
        policy = self.settings.model_copy(deep=True)
        original = policy.profiles["antigravity-read"].antigravity
        assert original is not None
        policy.profiles["antigravity-read"] = policy.profiles["antigravity-read"].model_copy(
            update={"antigravity": original.model_copy(update={"effort": "high"})},
        )
        self.rules.return_value = policy
        self.assertEqual(self._run(task_id), (task_id, "failed"))
        self.assertEqual(self.client.get(f"/api/tasks/{task_id}").json()["runtime"]["error_code"], "configuration")
        self.runner.readiness.assert_not_called()
        self.runner.execute.assert_not_called()

    def test_legacy_command_access_and_runtime_capability_validation(self) -> None:
        """기존 미지정 명령과 미승인 프로젝트·PM·기능 불일치 요청 확인"""
        runtime = {"mode": "automatic", "capability": "workspace_read"}
        self.assertEqual(self._request(project_id="private", runtime=runtime).status_code, 404)
        self.assertEqual(self._request(role_id="pm", runtime=runtime).status_code, 422)
        self.assertEqual(self._request(project_id=PROJECT_ID, runtime={
            "mode": "manual", "profile_id": "existing-api", "capability": "workspace_read",
        }).status_code, 422)
        task_id = self._enqueue()
        self.assertIsNone(self.client.get(f"/api/tasks/{task_id}").json()["runtime"])
        claimed = self.worker.claim_next()
        assert claimed is not None
        self.assertEqual((claimed.kind, claimed.task_id), ("command", task_id))
        self.runner.execute.assert_not_called()
