"""모델별 max_tokens 설정·검증 및 실행/테스트 적용 회귀 테스트.

실행 명령 (프로젝트 루트 기준):
    uv run --directory backend python -m unittest discover -s tests -v
"""

from __future__ import annotations

import pathlib
import sys
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydantic import ValidationError
from ruamel.yaml import YAML

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.modules.agents import agent_settings  # noqa: E402
from app.modules.agents.agent_settings import (  # noqa: E402
    AgentRole,
    AgentRoleLimitError,
    AgentRoleNotFoundError,
    AgentSeat,
    load_agent_settings,
    save_role_parallel_limit,
)
from app.modules.auth.github_auth import GitHubSession, require_github_session  # noqa: E402
from app.infrastructure.llm.llm_providers import LLM_PROVIDERS, resolve_model_max_tokens  # noqa: E402
from app.main import app  # noqa: E402
from app.modules.providers.provider_settings import (  # noqa: E402
    MAX_MODEL_MAX_TOKENS,
    MIN_MODEL_MAX_TOKENS,
    ModelReference,
    ProviderSettings,
    RoleModels,
)
from app.modules.providers.provider_settings_router import ModelTestRequest, test_provider_model  # noqa: E402
from app.modules.scheduling import scheduler_settings  # noqa: E402
from app.modules.tasks.command_runner import PM_PLAN_DEFAULT_MAX_TOKENS, _generate_plan  # noqa: E402
from app.modules.scheduling.scheduler_settings import (  # noqa: E402
    SchedulerSettings,
    load_scheduler_settings,
    save_scheduler_settings,
)


class ModelSettingsMaxTokensTests(unittest.TestCase):
    def test_providers_example_yaml_remains_backwards_compatible(self) -> None:
        """기존 max_tokens 없는 providers.yaml도 기본값 None으로 정상 로드되어야 한다."""
        raw = YAML(typ="safe", pure=True).load(
            (REPO_ROOT / "config" / "providers.example.yaml").read_text(encoding="utf-8")
        )
        settings = ProviderSettings.model_validate(raw)
        dev_models = settings.for_role("developer")
        self.assertEqual(dev_models.primary.provider, "nvidia")
        self.assertIsNone(dev_models.primary.max_tokens)

    def test_model_reference_accepts_reasoning_model_and_validates_max_tokens_bounds(self) -> None:
        """moonshotai/kimi-k3.1-pro 및 max_tokens 경계값이 정확히 검증되어야 한다."""
        kimi = ModelReference(
            provider="nvidia",
            model_id="moonshotai/kimi-k3.1-pro",
            max_tokens=16384,
        )
        self.assertEqual(kimi.max_tokens, 16384)
        self.assertEqual(
            ModelReference(provider="nvidia", model_id="m", max_tokens=MIN_MODEL_MAX_TOKENS).max_tokens,
            MIN_MODEL_MAX_TOKENS,
        )
        self.assertEqual(
            ModelReference(provider="nvidia", model_id="m", max_tokens=MAX_MODEL_MAX_TOKENS).max_tokens,
            MAX_MODEL_MAX_TOKENS,
        )

        for invalid in (MIN_MODEL_MAX_TOKENS - 1, MAX_MODEL_MAX_TOKENS + 1, 0, -100, "4096", True):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValidationError):
                    ModelReference(provider="nvidia", model_id="moonshotai/kimi-k3.1-pro", max_tokens=invalid)  # type: ignore[arg-type]

    def test_role_models_rejects_same_model_even_with_different_max_tokens(self) -> None:
        """같은 공급자·모델 ID는 max_tokens가 달라도 주/예비 모델로 중복 설정할 수 없다."""
        primary = ModelReference(provider="nvidia", model_id="moonshotai/kimi-k3.1-pro", max_tokens=16384)
        fallback_same = ModelReference(provider="nvidia", model_id="moonshotai/kimi-k3.1-pro", max_tokens=8192)
        with self.assertRaises(ValidationError):
            RoleModels(primary=primary, fallback=fallback_same)

        fallback_other = ModelReference(
            provider="nvidia",
            model_id="nvidia/nemotron-3.5-lightning-30b-a3b",
            max_tokens=4096,
        )
        valid = RoleModels(primary=primary, fallback=fallback_other)
        self.assertEqual(valid.primary.max_tokens, 16384)
        self.assertEqual(valid.fallback.max_tokens if valid.fallback else None, 4096)

    def test_probe_defaults_and_max_tokens_resolution_priority(self) -> None:
        """NVIDIA/OpenAI 기본 probe_max_tokens는 2048이며 명시값 > 공급자 기본값 > 작업 기본값 순으로 적용된다."""
        self.assertEqual(LLM_PROVIDERS["nvidia"].probe_max_tokens, 2048)
        self.assertEqual(LLM_PROVIDERS["openai"].probe_max_tokens, 2048)

        self.assertEqual(resolve_model_max_tokens("nvidia", 16384, default=4096), 16384)
        self.assertEqual(resolve_model_max_tokens("nvidia", None, default=4096), 4096)
        self.assertEqual(resolve_model_max_tokens("exaone", None, default=4096), 8192)
        self.assertEqual(resolve_model_max_tokens("exaone", 12000, default=4096), 12000)

    def test_provider_model_test_endpoint_uses_request_or_probe_max_tokens(self) -> None:
        """모델 테스트 요청에 max_tokens가 있으면 그대로 전달하고, 없으면 probe_max_tokens를 사용한다."""
        with patch("app.modules.providers.service.complete_model_text", return_value="OK") as mocked:
            response = test_provider_model(
                "nvidia",
                ModelTestRequest(model_id="moonshotai/kimi-k3.1-pro", max_tokens=16384),
                action="nvidia-model-test",
            )
            self.assertEqual(response.status_code, 204)
            self.assertEqual(mocked.call_args.kwargs["max_tokens"], 16384)

            response_default = test_provider_model(
                "nvidia",
                ModelTestRequest(model_id="moonshotai/kimi-k3.1-pro"),
                action="nvidia-model-test",
            )
            self.assertEqual(response_default.status_code, 204)
            self.assertEqual(mocked.call_args.kwargs["max_tokens"], 2048)

    def test_pm_plan_generation_applies_model_specific_max_tokens(self) -> None:
        """PM 계획 생성 시 모델에 설정된 max_tokens를 우선 사용하고 미설정 시 기본값을 사용한다."""
        roles = [
            AgentRole(
                role_id="pm",
                label="PM",
                max_parallel_runs=1,
                seats=[AgentSeat(seat_id="office-upper-top-center", appearance=0)],
            ),
            AgentRole(
                role_id="developer",
                label="Developer",
                max_parallel_runs=2,
                seats=[AgentSeat(seat_id="office-lower-row-1-left", appearance=1)],
            ),
        ]
        sample_plan = '{"steps":[{"step_key":"impl","role_id":"developer","instruction":"구현","depends_on":[]}]}'

        with patch("app.modules.tasks.command_runner.complete_model_text", return_value=sample_plan) as mocked:
            _generate_plan(
                "기능 구현",
                roles,
                ModelReference(provider="nvidia", model_id="moonshotai/kimi-k3.1-pro", max_tokens=16384),
                task_id="task-1",
                lease_token="lease-1",
            )
            self.assertEqual(mocked.call_args.kwargs["max_tokens"], 16384)

            _generate_plan(
                "기능 구현",
                roles,
                ModelReference(provider="nvidia", model_id="nvidia/nemotron-3.5-lightning-30b-a3b"),
                task_id="task-2",
                lease_token="lease-2",
            )
            self.assertEqual(mocked.call_args.kwargs["max_tokens"], PM_PLAN_DEFAULT_MAX_TOKENS)


class ParallelLimitSettingsApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self._sched_path = pathlib.Path(self._tmpdir.name) / "scheduler.yaml"
        self._agents_path = pathlib.Path(self._tmpdir.name) / "agents.yaml"
        self._original_overrides = dict(app.dependency_overrides)
        app.dependency_overrides[require_github_session] = lambda: GitHubSession(
            session_id="sess-parallel-settings",
            access_token="gho_test",
            login="tester",
            expires_at=9999999999.0,
        )

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(self._original_overrides)
        self._tmpdir.cleanup()

    def test_save_scheduler_settings_writes_atomically_and_reloads(self) -> None:
        """save_scheduler_settings는 임시 파일 교체로 저장하고 잔여 파일 없이 재로드되어야 한다."""
        target = SchedulerSettings(
            max_concurrent_tasks=6,
            model_max_parallel_runs={},
            provider_model_max_parallel_runs={
                "nvidia": {"moonshotai/kimi-k3.1-pro": 2},
                "openai": {"gpt-5.4": 0},
            },
        )
        save_scheduler_settings(target, self._sched_path)

        loaded = load_scheduler_settings(self._sched_path)
        self.assertEqual(loaded, target)
        self.assertEqual([item.name for item in pathlib.Path(self._tmpdir.name).iterdir()], ["scheduler.yaml"])

    def test_save_role_parallel_limit_validates_seat_bounds_and_persists(self) -> None:
        """save_role_parallel_limit는 좌석 수 상한·역할 존재를 검증하고 agents.yaml에 저장해야 한다."""
        with self.assertRaises(AgentRoleNotFoundError):
            save_role_parallel_limit("unknown-role", 1, self._agents_path)

        with self.assertRaises(AgentRoleLimitError):
            save_role_parallel_limit("developer", 7, self._agents_path)

        with self.assertRaises(AgentRoleLimitError):
            save_role_parallel_limit("pm", -1, self._agents_path)

        updated = save_role_parallel_limit("developer", 4, self._agents_path)
        self.assertEqual(updated.max_parallel_runs, 4)
        self.assertEqual(len(updated.seats), 6)

        reloaded = load_agent_settings(self._agents_path)
        developer = next(role for role in reloaded.roles if role.role_id == "developer")
        self.assertEqual(developer.max_parallel_runs, 4)

    def test_scheduler_and_role_parallel_limit_endpoints(self) -> None:
        """전역·모델·역할별 한도 API는 헤더·범위 검증과 seat_count 응답을 정확히 처리해야 한다."""
        with (
            patch.object(scheduler_settings, "SCHEDULER_SETTINGS_PATH", self._sched_path),
            patch.object(agent_settings, "AGENT_SETTINGS_PATH", self._agents_path),
        ):
            client = TestClient(app)

            initial = client.get("/api/model-settings")
            self.assertEqual(initial.status_code, 200)
            initial_roles = {role["role_id"]: role for role in initial.json()["roles"]}
            self.assertEqual(initial_roles["developer"]["seat_count"], 6)
            self.assertEqual(initial_roles["pm"]["seat_count"], 1)

            # 전역·모델 한도 저장 검증
            self.assertEqual(
                client.put("/api/model-settings/scheduler", json={"max_concurrent_tasks": 4}).status_code,
                403,
            )
            sched_headers = {"X-Office-Action": "scheduler-settings-update"}
            self.assertEqual(
                client.put(
                    "/api/model-settings/scheduler",
                    headers=sched_headers,
                    json={"max_concurrent_tasks": 0, "provider_model_max_parallel_runs": {}},
                ).status_code,
                422,
            )
            self.assertEqual(
                client.put(
                    "/api/model-settings/scheduler",
                    headers=sched_headers,
                    json={
                        "max_concurrent_tasks": 4,
                        "provider_model_max_parallel_runs": {"unknown": {"test/model": 1}},
                    },
                ).status_code,
                422,
            )
            self.assertEqual(
                client.put(
                    "/api/model-settings/scheduler",
                    headers=sched_headers,
                    json={
                        "max_concurrent_tasks": 4,
                        "provider_model_max_parallel_runs": {
                            "gemini": {
                                "gemini-2.5-flash": 2,
                                "models/gemini-2.5-flash": 1,
                            }
                        },
                    },
                ).status_code,
                422,
            )

            saved_sched = client.put(
                "/api/model-settings/scheduler",
                headers=sched_headers,
                json={
                    "max_concurrent_tasks": 5,
                    "provider_model_max_parallel_runs": {
                        "nvidia": {"moonshotai/kimi-k3.1-pro": 2, "test/paused": 0},
                        "gemini": {"models/gemini-2.5-flash": 3},
                    },
                },
            )
            self.assertEqual(saved_sched.status_code, 204)

            # 역할 한도 저장 검증
            self.assertEqual(
                client.put(
                    "/api/model-settings/roles/developer/parallel-limit",
                    json={"max_parallel_runs": 3},
                ).status_code,
                403,
            )
            role_headers = {"X-Office-Action": "role-parallel-limit-update"}
            self.assertEqual(
                client.put(
                    "/api/model-settings/roles/missing/parallel-limit",
                    headers=role_headers,
                    json={"max_parallel_runs": 1},
                ).status_code,
                404,
            )
            self.assertEqual(
                client.put(
                    "/api/model-settings/roles/developer/parallel-limit",
                    headers=role_headers,
                    json={"max_parallel_runs": 7},
                ).status_code,
                422,
            )
            self.assertEqual(
                client.put(
                    "/api/model-settings/roles/developer/parallel-limit",
                    headers=role_headers,
                    json={"max_parallel_runs": 6},
                ).status_code,
                204,
            )
            self.assertEqual(
                client.put(
                    "/api/model-settings/roles/pm/parallel-limit",
                    headers=role_headers,
                    json={"max_parallel_runs": 0},
                ).status_code,
                204,
            )

            after = client.get("/api/model-settings").json()
            self.assertEqual(after["max_concurrent_tasks"], 5)
            providers = {p["provider_id"]: p for p in after["providers"]}
            self.assertEqual(
                providers["nvidia"]["model_max_parallel_runs"], {"moonshotai/kimi-k3.1-pro": 2, "test/paused": 0},
            )
            self.assertEqual(providers["gemini"]["model_max_parallel_runs"], {"gemini-2.5-flash": 3})
            roles = {r["role_id"]: r for r in after["roles"]}
            self.assertEqual(roles["developer"]["max_parallel_runs"], 6)
            self.assertEqual(roles["developer"]["seat_count"], 6)
            self.assertEqual(roles["pm"]["max_parallel_runs"], 0)


if __name__ == "__main__":
    unittest.main()
