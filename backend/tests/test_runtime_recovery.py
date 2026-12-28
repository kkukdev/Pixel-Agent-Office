"""만료 임대와 응답 유실에서 통합 워커의 결과·이벤트 복구 검증"""

from unittest.mock import patch

import test_runtime_ui as runtime_ui
from sqlalchemy import text

from app.modules.runtimes.contracts import RunnerAttemptStatus, RuntimeAttempt, RuntimeEvent, RuntimeResult
from app.modules.runtimes.runner_transport import RunnerRequestError
from app.modules.runtimes.runtime_profiles import RuntimeRunnerDefinition
from app.modules.runtimes.runtime_repository import append_runtime_event, list_runtime_events
from app.modules.tasks import runtime_execution, runtime_recovery
from app.modules.tasks.task_query_repository import list_task_status_events
from app.workers.task_leases import TaskLeaseLostError
from app.workers.unified_dispatch import UnifiedTaskClaimer


class RuntimeRecoveryTests(runtime_ui.RuntimeScreenFixture):
    """SQLite·Task API·통합 워커를 사용한 재연결과 재시작 회귀"""

    def _queue_codex(self) -> str:
        """복구 시에도 원래 실행기 선택을 유지하는 구독 명령 접수"""
        self.settings.runners["original"] = RuntimeRunnerDefinition(runtime="codex_cli", port=8081)
        self.settings.runner_bindings["codex_cli"] = "original"
        return self._enqueue(project_id=runtime_ui.PROJECT_ID, permission_mode="B",
                             runtime={"mode": "automatic", "capability": "workspace_read"})

    def test_response_loss_recovers_only_once_and_replays_after_sequence(self) -> None:
        """끊긴 응답을 시도 상태로 복구하고 순번·중복 종료·SSE 커서 검증"""
        task_id = self._queue_codex()
        self.runner.execute.side_effect = RunnerRequestError("connection")

        def status(attempt: RuntimeAttempt, runtime: str, *, timeout: float) -> RunnerAttemptStatus:
            """같은 시도의 진행 상태를 거쳐 종료 상태를 반환하는 Runner 대역"""
            self.assertGreater(timeout, 0)
            if self.runner.attempt_status.call_count == 1:
                return RunnerAttemptStatus(runtime=runtime, attempt=attempt, state="running")
            result = RuntimeResult(attempt=attempt, status="completed", summary="같은 시도의 읽기 결과")
            return RunnerAttemptStatus(runtime=runtime, attempt=attempt, state="finished", result=result)

        self.runner.attempt_status.side_effect = status
        claimed = self.worker.claim_next()
        assert claimed is not None and claimed.runtime is not None
        run, task = claimed.runtime.run, claimed.runtime.task
        with self.engine.connect() as connection:
            cursor = connection.execute(text("SELECT max(id) FROM task_status_history")).scalar_one()
        self.assertEqual(runtime_execution.execute_claimed_runtime_command(claimed.runtime, runner=self.runner), (task_id, "completed"))
        self.runner.execute.assert_called_once()
        self.runner.cancel.assert_not_called()
        self.assertIsNone(self.worker.claim_next())
        first = list_task_status_events(cursor)
        self.assertEqual([(row.task_id, row.status) for row in first], [(task_id, "completed")])
        self.assertEqual(list_task_status_events(first[-1].id), [])
        with self.engine.begin() as connection:
            replay = list_runtime_events(connection, run.run_id, after_seq=2)
            self.assertEqual([(event.seq, event.kind) for event in replay], [(3, "progress"), (4, "completed")])
            self.assertEqual(list_runtime_events(connection, run.run_id, after_seq=3), replay[1:])
            self.assertFalse(append_runtime_event(connection, replay[-1], lease_token=task.lease_token))
        self.assertEqual(self.client.get(f"/api/tasks/{task_id}").json()["result_markdown"], "같은 시도의 읽기 결과")

    def test_restarted_runner_with_no_attempt_result_does_not_execute_again(self) -> None:
        """재시작한 Runner의 미확인 응답에서 같은 모델이나 API로 재전송하지 않음"""
        task_id = self._queue_codex()
        self.runner.execute.side_effect = RunnerRequestError("connection")
        self.runner.attempt_status.side_effect = lambda attempt, runtime, **_: RunnerAttemptStatus(
            attempt=attempt, runtime=runtime, state="unknown",
        )
        self.runner.cancel.side_effect = RunnerRequestError("invalid_response")
        self.assertEqual(self._run(task_id), (task_id, "failed"))
        self.assertIsNone(self.worker.claim_next())
        self.assertEqual(self.client.get(f"/api/tasks/{task_id}").json()["runtime"]["error_code"], "connection")
        self.runner.execute.assert_called_once()
        self.api_key.assert_not_called()

    def test_restarted_worker_cancels_only_expired_attempt_and_discards_late_result(self) -> None:
        """새 워커에서 만료된 임대와 원래 Runner만 조회·취소하고 늦은 결과 거절"""
        task_id = self._queue_codex()
        claimed = self.worker.claim_next()
        assert claimed is not None and claimed.runtime is not None
        run = runtime_execution._start_attempt(claimed.runtime.task, claimed.runtime.run)
        attempt = RuntimeAttempt(task_id=task_id, run_id=run.run_id, attempt_id=run.attempt_id)
        restarted = UnifiedTaskClaimer(roles=["developer"], include_reviews=False)
        self.settings.runner_bindings["codex_cli"] = "replacement"
        self.runner.attempt_status.return_value = RunnerAttemptStatus(attempt=attempt, runtime="codex_cli", state="running")
        with (
            patch.object(runtime_recovery, "load_runtime_profiles", return_value=self.settings),
            patch.object(runtime_recovery, "runner_link", return_value=self.runner) as link,
        ):
            self.assertIsNone(restarted.claim_next())
            link.assert_not_called()
            with self.engine.begin() as connection:
                connection.execute(text("UPDATE tasks SET lease_expires_at = unixepoch() - 1 WHERE task_id = :id"), {"id": task_id})
            self.assertIsNone(restarted.claim_next())
            self.assertIsNone(restarted.claim_next())
            link.assert_called_once_with(self.settings, "codex_cli", "original")
        self.runner.attempt_status.assert_called_once_with(attempt, "codex_cli", timeout=2.0)
        self.runner.cancel.assert_called_once_with(attempt)
        self.runner.execute.assert_not_called()
        with self.assertRaises(TaskLeaseLostError):
            result = RuntimeResult(attempt=attempt, status="completed", summary="만료된 시도 결과")
            runtime_execution._finish_selected(claimed.runtime.task, "developer", run, result, reconnected=True)
        with self.engine.connect() as connection:
            events = list_runtime_events(connection, run.run_id)
        self.assertEqual([event.kind for event in events], ["reserved", "started", "timed_out"])
        detail = self.client.get(f"/api/tasks/{task_id}").json()
        self.assertEqual((detail["status"], detail["runtime"]["status"], detail["result_markdown"]), ("failed", "timed_out", None))
