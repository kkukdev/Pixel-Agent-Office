"""구독 공유 한도, 운영 상태와 민감정보 제외 감사 흐름 검증"""

import logging
from time import time
from unittest.mock import patch

import test_runtime_ui as runtime_ui
from sqlalchemy import text
from test_operational_logging import _MemoryLogHandler

from app.core import operational_log
from app.modules.operations import operations_router
from app.modules.runtimes.contracts import RuntimeResult
from app.modules.runtimes.runner_transport import RunnerRequestError
from app.modules.runtimes.runtime_profiles import RuntimeProfileDefinition


class RuntimeOperationsTests(runtime_ui.RuntimeScreenFixture):
    """임시 DB·관리 API·통합 워커를 거치는 운영 진단 확인"""

    def setUp(self) -> None:
        """테스트 운영 API와 메모리 감사 로그 연결"""
        super().setUp()
        self.enterContext(patch.object(operations_router, "engine", self.engine))
        self.logs = _MemoryLogHandler()
        self.enterContext(patch.multiple(operational_log.logger, handlers=[self.logs], level=logging.INFO,
                                         disabled=False, propagate=False))

    def _queue_profile(self, profile_id: str, *, instruction: str = "fixture-private-instruction") -> str:
        """같은 프로젝트의 지정 프로필로 단건 검증 요청 접수"""
        return self._enqueue(project_id=runtime_ui.PROJECT_ID, permission_mode="B", instruction=instruction,
                             runtime={"mode": "manual", "capability": "workspace_read", "profile_id": profile_id})

    def test_shared_limit_blocks_other_profile_until_reset_and_fresh_probe(self) -> None:
        """같은 공급자의 다른 프로필을 막고 갱신 뒤에도 신선한 잔여량만 허용"""
        self.settings.profiles["codex-alternate"] = RuntimeProfileDefinition(runtime="codex_cli")
        self.settings.projects[runtime_ui.PROJECT_ID].allowed_profiles.append("codex-alternate")
        reset_at = int(time()) + 60
        self.runner.execute.side_effect = lambda request: RuntimeResult(
            attempt=request.attempt, status="failed", error_code="subscription_limit", quota_reset_at=reset_at,
        )
        exhausted = self._queue_profile("codex-read")
        self.assertEqual(self._run(exhausted), (exhausted, "failed"))
        blocked = self._queue_profile("codex-alternate")
        self.assertEqual(self._run(blocked), (blocked, "failed"))
        self.runner.readiness.assert_called_once()
        self.runner.execute.assert_called_once()
        self.api_key.assert_not_called()

        catalog = self.client.get("/api/runtime/profiles").json()["profiles"]
        for profile in (p for p in catalog if p["runtime"] == "codex_cli"):
            self.assertEqual((profile["ready"], profile["quota_reset_at"], profile["subscription"]["quota"]),
                             (False, reset_at, "exhausted"))
        with patch.object(self.runner, "readiness", side_effect=RunnerRequestError("connection")):
            catalog = self.client.get("/api/runtime/profiles").json()["profiles"]
            codex_profile = next(profile for profile in catalog if profile["runtime"] == "codex_cli")
            self.assertEqual((codex_profile["error_code"], codex_profile["quota_reset_at"]), ("connection", reset_at))
        ops = self.client.get("/api/operations/status")
        self.assertEqual(ops.status_code, 200, ops.text)
        self.assertEqual(ops.headers["cache-control"], "no-store")
        self.assertEqual(ops.json()["research_retry"], {"waiting": 0, "next_retry_at": None})
        codex = ops.json()["subscriptions"][0]
        self.assertEqual((codex["last_status"], codex["last_error_code"], codex["quota_reset_at"], codex["waiting_for_quota_reset"]),
                         ("failed", "subscription_limit", reset_at, True))
        self.assertNotIn(exhausted, ops.text)
        self.assertNotIn(blocked, ops.text)

        def result(request):
            """별도 공급자 또는 새로 확인한 구독의 읽기 성공 반환"""
            return RuntimeResult(attempt=request.attempt, status="completed", summary="fixture-private-output")

        self.runner.execute.side_effect = result
        other = self._queue_profile("antigravity-read")
        self.assertEqual(self._run(other), (other, "completed"))
        with self.engine.begin() as connection:
            # 시간 경과를 재현하기 위해 테스트 DB의 소진 시각과 갱신 시각만 이동
            connection.execute(text("""
                UPDATE runtime_runs SET updated_at = unixepoch() - 120, quota_reset_at = unixepoch() - 60
                WHERE runtime = 'codex_cli' AND error_code = 'subscription_limit'
            """))
        renewed = self._queue_profile("codex-alternate")
        self.assertEqual(self._run(renewed), (renewed, "completed"))
        audits = [row for row in self.logs.records if row["event"] == "runtime_quota_blocked"]
        self.assertEqual([(row["task_id"], row["status"], row["quota_reset_at"]) for row in audits],
                         [(exhausted, "execution", reset_at), (blocked, "preflight", reset_at)])
        self.assertNotIn("fixture-private-", "\n".join(self.logs.raw_messages))
        self.assertNotIn("test-token", "\n".join(self.logs.raw_messages))

    def test_readiness_and_status_retry_audit_contains_only_diagnostics(self) -> None:
        """비용 차단 미확인 및 응답 유실을 정규화하고 모델·API 재전송 차단"""
        self.runner.readiness.side_effect = lambda profile: self._readiness(profile).model_copy(update={"credits_blocked": False})
        task = self._queue_profile("codex-read")
        self.assertEqual(self._run(task), (task, "failed"))
        self.runner.execute.assert_not_called()
        self.runner.readiness.side_effect = self._readiness
        self.runner.execute.side_effect = RunnerRequestError("connection")
        self.runner.attempt_status.side_effect = RunnerRequestError("connection")
        failed = self._queue_profile("codex-read")
        self.assertEqual(self._run(failed), (failed, "failed"))
        self.runner.execute.assert_called_once()
        self.api_key.assert_not_called()
        events = {row["event"]: row for row in self.logs.records}
        self.assertEqual(events["runtime_readiness_blocked"]["error_code"], "credits_not_blocked")
        self.assertEqual(events["runtime_status_retry"]["status"], "unconfirmed")
        self.assertNotIn("fixture-private-", "\n".join(self.logs.raw_messages))
        with patch.object(runtime_ui.app, "dependency_overrides", {}):
            self.assertEqual(self.client.get("/api/operations/status").status_code, 401)
