"""Antigravity 목록·설정 저장·기존 실행 계약의 회귀 검증"""

import tempfile
import unittest
from pathlib import Path
from time import time
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app.core import database
from app.modules.auth.github_auth import require_github_session
from app.modules.runtimes import runtime_profiles, runtime_router
from app.modules.runtimes.contracts import AntigravityModelCatalog, AntigravityOptions, SubscriptionReadiness
from app.modules.runtimes.runner_transport import RunnerRequestError
from app.modules.runtimes.subscription_client import SubscriptionRunnerClient


_FIXTURE = """# 보존할 설정 주석
profiles:
  antigravity-read: &shared
    runtime: antigravity_cli
    antigravity:
      model_id: gemini-helium
      effort: low  # 기본 확인용 강도
  antigravity-copy: *shared
  codex-read:
    runtime: codex_cli
projects:
  workspace:
    allowed_profiles: [antigravity-read, existing-api]
    automatic:
      workspace_read: antigravity-read
"""
_SAVE_URL = "/api/runtime/profiles/antigravity-read/antigravity"
_ACTION = {"X-Office-Action": "runtime-antigravity-update"}
_OLD = {"model_id": "gemini-helium", "effort": "low"}


class AntigravitySettingsTests(unittest.TestCase):
    """임시 YAML과 신뢰된 모의 실행기로 인증·저장·충돌·준비 상태 검증"""

    def setUp(self) -> None:
        """임시 설정 파일과 인증·목록 대역 준비"""
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = root / "runtime-profiles.yaml"
        self.path.write_text(_FIXTURE, encoding="utf-8")
        self.enterContext(patch.object(runtime_profiles, "RUNTIME_PROFILES_PATH", self.path))
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        self.enterContext(patch.object(database, "engine", engine))
        self.enterContext(patch.object(runtime_router, "last_subscription_limit", return_value=None))
        app = FastAPI()
        app.include_router(runtime_router.runtime_router)
        self.app = app
        app.dependency_overrides[require_github_session] = lambda: object()
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.runner = Mock(spec=SubscriptionRunnerClient)
        self.runner.antigravity_models.return_value = AntigravityModelCatalog.model_validate({
            "models": [
                {"model_id": "gemini-helium", "efforts": ["low", "medium"]},
                {"model_id": "gemini-4-neon", "efforts": ["high"]},
            ],
        })
        self.runner.readiness.side_effect = lambda _profile: SubscriptionReadiness(
            ready=True, auth_mode="google", paid_subscription=True, credits_blocked=True,
            included_quota_available=True, checked_at=int(time()),
        )
        self.configured = self.enterContext(patch.object(
            runtime_router, "configured_subscription_runner", return_value=self.runner,
        ))

    def test_catalog_requires_session_and_fails_closed_when_runner_missing(self) -> None:
        """인증된 세션만 계정 카탈로그를 조회하고 연결 실패 시 추정된 목록 미제공"""
        url = "/api/runtime/antigravity/models"
        self.assertEqual(self.client.get(url).json()["models"][1]["efforts"], ["high"])
        with patch.object(self.app, "dependency_overrides", {}):
            self.assertEqual(self.client.get(url).status_code, 401)
        self.configured.return_value = None
        self.assertEqual(self.client.get(url).status_code, 503)
        self.configured.return_value = self.runner
        self.runner.antigravity_models.side_effect = RunnerRequestError("authentication")
        self.assertIn("로그인", self.client.get(url).json()["detail"])
        self.assertEqual(self.path.read_text(encoding="utf-8"), _FIXTURE)

    def test_default_effort_preserves_other_profiles_and_activates_saved_model(self) -> None:
        """대상만 저장하고 기본 강도·YAML 앵커·주석·프로젝트 규칙 보존"""
        selected = {"model_id": "gemini-4-neon", "effort": None}
        response = self.client.put(_SAVE_URL, headers=_ACTION, json={"expected": _OLD, "selection": selected})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["antigravity"], selected)
        settings = runtime_profiles.load_runtime_profiles()
        self.assertEqual(settings.profiles["antigravity-copy"].antigravity, AntigravityOptions(**_OLD))
        self.assertEqual(settings.projects["workspace"].automatic, {"workspace_read": "antigravity-read"})
        self.assertIn("# 보존할 설정 주석", self.path.read_text(encoding="utf-8"))
        self.assertIn("# 기본 확인용 강도", self.path.read_text(encoding="utf-8"))
        profile = runtime_profiles.resolve_runtime_profile("developer", profile_id="antigravity-read")
        self.assertEqual(profile.antigravity, AntigravityOptions(**selected))
        self.assertEqual(self.runner.readiness.call_args.args[0].antigravity, profile.antigravity)
        all_profiles = self.client.get("/api/runtime/profiles").json()["profiles"]
        self.assertEqual(next(item for item in all_profiles if item["profile_id"] == "antigravity-read")["antigravity"], selected)

    def test_unknown_effort_and_profile_are_not_saved(self) -> None:
        """지원이 중단된 모델·강도, 비대상 프로필과 변경 헤더 누락을 거절"""
        data = {"expected": _OLD, "selection": {"model_id": "gemini-4-neon", "effort": "xhigh"}}
        self.assertEqual(self.client.put(_SAVE_URL, json=data).status_code, 403)
        self.assertEqual(self.client.put(_SAVE_URL.replace("antigravity-read", "codex-read"), headers=_ACTION, json=data).status_code, 404)
        self.assertEqual(self.client.put(_SAVE_URL, headers=_ACTION, json=data).status_code, 422)
        data["selection"] = {"model_id": "removed-model", "effort": None}
        self.assertEqual(self.client.put(_SAVE_URL, headers=_ACTION, json=data).status_code, 422)
        self.assertEqual(self.path.read_text(encoding="utf-8"), _FIXTURE)
        self.runner.readiness.assert_not_called()

    def test_stale_edit_is_rejected_and_quota_stays_blocked_after_save(self) -> None:
        """유효한 설정을 저장한 뒤에도 한도 소진 상태 유지 및 이전 편집 덮어쓰기 방지"""
        self.runner.readiness.side_effect = None
        self.runner.readiness.return_value = SubscriptionReadiness(
            ready=False, auth_mode="google", paid_subscription=True, credits_blocked=True,
            included_quota_available=False, error_code="subscription_limit", quota_reset_at=1_900_000_000,
        )
        medium = {"model_id": "gemini-helium", "effort": "medium"}
        response = self.client.put(_SAVE_URL, headers=_ACTION, json={"expected": _OLD, "selection": medium})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual((response.json()["ready"], response.json()["error_code"]), (False, "subscription_limit"))
        self.assertEqual(response.json()["quota_reset_at"], 1_900_000_000)
        response = self.client.put(_SAVE_URL, headers=_ACTION, json={
            "expected": _OLD, "selection": {"model_id": "gemini-4-neon", "effort": "high"},
        })
        self.assertEqual(response.status_code, 409)
        self.assertEqual(runtime_profiles.load_runtime_profiles().profiles["antigravity-read"].antigravity,
                         AntigravityOptions(**medium))
