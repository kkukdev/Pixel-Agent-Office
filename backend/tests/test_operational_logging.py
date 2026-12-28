"""구조화 운영 로그 필드 출력 및 민감 정보 비노출 검증 테스트

실행 명령(backend 디렉토리 기준):
    uv run python -m unittest tests/test_operational_logging.py -v
"""

from __future__ import annotations

import json
import logging
import pathlib
import sys
import tempfile
import unittest
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from time import monotonic
from unittest.mock import patch

from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import IntegrityError

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core import database, operational_log  # noqa: E402
from app.modules.agents.agent_settings import AgentRole, AgentSeat  # noqa: E402
from app.modules.auth.github_auth import GitHubSession, SESSION_COOKIE, require_github_session  # noqa: E402
from app.infrastructure.github.github_review_publisher import GitHubReviewPublicationError  # noqa: E402
from app.infrastructure.llm.llm import LLMProviderError  # noqa: E402
from app.main import app  # noqa: E402
from app.modules.permissions import permission_repository  # noqa: E402
from app.modules.providers import service as provider_service  # noqa: E402
from app.modules.providers.provider_settings import ModelReference, RoleModels  # noqa: E402
from app.modules.tasks import task_repository  # noqa: E402
from app.modules.reviews import external_execution_repository  # noqa: E402
from app.modules.reviews import publication_service, review_publication_repository  # noqa: E402
from app.modules.reviews.review_task_repository import claim_review_task  # noqa: E402
from app.modules.orchestration import plan_repository  # noqa: E402
from app.modules.operations import operations_router  # noqa: E402
from app.modules.scheduling import research_retry_repository  # noqa: E402
from app.modules.scheduling import research_schedule_repository  # noqa: E402
from app.modules.scheduling import research_scheduler  # noqa: E402
from app.modules.tasks import command_runner  # noqa: E402
from app.workers import model_execution, task_leases  # noqa: E402
from app.modules.tasks.command_repository import ClaimedCommandTask  # noqa: E402
from app.modules.reviews.external_execution_repository import ExternalExecution  # noqa: E402
from app.workers.model_execution import TaskModelRunner  # noqa: E402
from app.modules.scheduling.research_schedule_repository import ResearchScheduleRequest  # noqa: E402
from app.modules.scheduling.scheduler_settings import SchedulerSettings  # noqa: E402


class _MemoryLogHandler(logging.Handler):
    """운영 로거가 출력한 JSON 레코드를 메모리 목록으로 수집하는 테스트 핸들러"""

    def __init__(self) -> None:
        super().__init__()
        self.raw_messages: list[str] = []
        self.records: list[dict[str, object]] = []

    def emit(self, record: logging.LogRecord) -> None:
        message = record.getMessage()
        self.raw_messages.append(message)
        self.records.append(json.loads(message))


class OperationalLoggingUnitTests(unittest.TestCase):
    """구조화 JSON 로그 필드, API 기동 로거, 폴백·인증·게시 실패 로그 및 민감 정보 비노출 검증"""

    def setUp(self) -> None:
        self._previous_handlers = list(operational_log.logger.handlers)
        self._previous_level = operational_log.logger.level
        self._previous_disabled = operational_log.logger.disabled
        self._previous_propagate = operational_log.logger.propagate
        self.handler = _MemoryLogHandler()
        operational_log.logger.handlers[:] = [self.handler]
        operational_log.logger.setLevel(logging.INFO)
        operational_log.logger.disabled = False
        operational_log.logger.propagate = False

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        if hasattr(app.state, "github_session"):
            app.state.github_session = None
        operational_log.logger.handlers[:] = self._previous_handlers
        operational_log.logger.setLevel(self._previous_level)
        operational_log.logger.disabled = self._previous_disabled
        operational_log.logger.propagate = self._previous_propagate

    def test_configure_api_logging_and_lifespan_emit_json_events(self) -> None:
        """configure_api_logging 초기화 및 FastAPI lifespan 기동·종료 이벤트 JSON 출력 확인"""
        with patch("app.main.configure_api_logging", wraps=operational_log.configure_api_logging) as mocked_init:
            with patch.object(operational_log, "_configure_stream_logging") as mocked_stream:
                with TestClient(app) as client:
                    response = client.get("/api/health")
                    self.assertEqual(response.status_code, 200)
            mocked_init.assert_called_once()
            mocked_stream.assert_called_once()

        events = [record["event"] for record in self.handler.records]
        self.assertIn("api_started", events)
        self.assertIn("api_stopped", events)
        for record in self.handler.records:
            self.assertIn("timestamp", record)

    def test_trace_external_request_records_code_and_omits_raw_exception_message(self) -> None:
        """외부 요청 실패 로그가 error_code·error_type만 기록하고 예외 원문을 노출하지 않음"""
        sentinel_secret = "SECRET-RAW-ERROR-DETAIL-9999"
        with self.assertRaises(LLMProviderError):
            with operational_log.trace_external_request(
                "task-trace-1",
                "nvidia",
                "generate_pm_plan",
                provider="nvidia",
                model_id="moonshotai/kimi-k3.1-pro",
            ):
                raise LLMProviderError("upstream_timeout", f"민감 예외 원문 {sentinel_secret}", retryable=True)

        self.assertEqual([r["event"] for r in self.handler.records], [
            "external_request_started",
            "external_request_failed",
        ])
        failed = self.handler.records[1]
        self.assertEqual(failed["task_id"], "task-trace-1")
        self.assertEqual(failed["provider"], "nvidia")
        self.assertEqual(failed["model_id"], "moonshotai/kimi-k3.1-pro")
        self.assertEqual(failed["operation"], "generate_pm_plan")
        self.assertEqual(failed["error_code"], "upstream_timeout")
        self.assertEqual(failed["error_type"], "LLMProviderError")
        self.assertIsInstance(failed["elapsed_ms"], int)
        self.assertNotIn(sentinel_secret, "\n".join(self.handler.raw_messages))

    def test_provider_key_update_logs_event_without_leaking_api_key(self) -> None:
        """공급자 API 키 저장·실패 로그에 키 원문이 절대 노출되지 않음"""
        fake_api_key = "fake-provider-key-sentinel-abcd1234"
        upstream_detail = "fixture-provider-raw-response"
        app.dependency_overrides[require_github_session] = lambda: GitHubSession(
            session_id="sess-test",
            access_token="fake-oauth-token-sentinel",
            login="admin",
            expires_at=monotonic() + 3600,
        )

        client = TestClient(app)
        with (
            patch.object(provider_service, "validate_provider_key") as validate_key,
            patch.object(provider_service, "save_provider_key") as save_key,
        ):
            response = client.put(
                "/api/model-settings/providers/nvidia/key",
                headers={"X-Office-Action": "provider-key-update"},
                json={"api_key": fake_api_key},
            )
            validate_key.side_effect = LLMProviderError("authentication", upstream_detail)
            failed = client.put(
                "/api/model-settings/providers/nvidia/key",
                headers={"X-Office-Action": "provider-key-update"},
                json={"api_key": fake_api_key},
            )
            save_key.assert_called_once_with("NVIDIA_API_KEY", fake_api_key)
        self.assertEqual(response.status_code, 204)
        self.assertEqual(failed.status_code, 422)
        self.assertNotIn(fake_api_key, failed.text)
        self.assertNotIn(upstream_detail, failed.text)

        self.assertEqual(len(self.handler.records), 2)
        record = self.handler.records[0]
        self.assertEqual(record["event"], "provider_key_updated")
        self.assertEqual(record["provider"], "nvidia")
        self.assertEqual(record["status"], "saved")
        failure_record = self.handler.records[1]
        self.assertEqual(failure_record["event"], "provider_key_update_failed")
        self.assertEqual(failure_record["error_code"], "authentication")
        self.assertEqual(failure_record["http_status"], 422)
        all_logs = "\n".join(self.handler.raw_messages)
        self.assertNotIn(fake_api_key, all_logs)
        self.assertNotIn(upstream_detail, all_logs)
        self.assertNotIn("fake-oauth-token-sentinel", all_logs)

    def test_expired_github_session_logs_without_leaking_tokens(self) -> None:
        """만료된 관리자 세션 요청 시 세션 만료 로그 기록 및 세션 ID·액세스 토큰 비노출"""
        fake_session_id = "fake-session-cookie-sentinel-7777"
        fake_access_token = "fake-github-oauth-token-sentinel-8888"
        app.state.github_session = GitHubSession(
            session_id=fake_session_id,
            access_token=fake_access_token,
            login="admin",
            expires_at=monotonic() - 10,
        )

        client = TestClient(app, cookies={SESSION_COOKIE: fake_session_id})
        response = client.get("/api/auth/github/session")
        self.assertEqual(response.status_code, 401)

        events = [record["event"] for record in self.handler.records]
        self.assertIn("auth_session_expired", events)
        all_logs = "\n".join(self.handler.raw_messages)
        self.assertNotIn(fake_session_id, all_logs)
        self.assertNotIn(fake_access_token, all_logs)

    def test_model_fallback_logs_switched_and_skipped(self) -> None:
        """예비 모델 전환 성공과 한도 초과 미전환 시 구조화 폴백 로그 기록 확인"""
        models = RoleModels(
            primary=ModelReference(provider="nvidia", model_id="primary-model"),
            fallback=ModelReference(provider="openai", model_id="fallback-model"),
        )
        scheduler = SchedulerSettings(max_concurrent_tasks=2)

        runner_switch = TaskModelRunner("task-fb-1", "lease-1", models, scheduler)
        calls: list[str] = []

        def fail_primary_then_succeed(selected: ModelReference) -> str:
            calls.append(selected.model_id)
            if selected.model_id == "primary-model":
                raise LLMProviderError("upstream_error", "temporary failure", retryable=True)
            return "ok"

        with (
            patch.object(model_execution, "provider_has_key", return_value=True),
            patch.object(model_execution, "switch_task_lease_model", return_value=True),
        ):
            self.assertEqual(runner_switch.run(fail_primary_then_succeed), "ok")

        self.assertEqual(calls, ["primary-model", "fallback-model"])
        switched = next(r for r in self.handler.records if r["event"] == "model_fallback_switched")
        self.assertEqual(switched["provider"], "openai")
        self.assertEqual(switched["model_id"], "fallback-model")
        self.assertEqual(switched["error_code"], "upstream_error")

        self.handler.records.clear()
        runner_skip = TaskModelRunner("task-fb-2", "lease-2", models, scheduler)
        with (
            patch.object(model_execution, "provider_has_key", return_value=True),
            patch.object(model_execution, "switch_task_lease_model", return_value=False),
        ):
            with self.assertRaises(LLMProviderError):
                runner_skip.run(fail_primary_then_succeed)

        skipped = next(r for r in self.handler.records if r["event"] == "model_fallback_skipped")
        self.assertEqual(skipped["status"], "limit_reached")
        self.assertEqual(skipped["provider"], "openai")

    def test_review_publication_reconcile_and_confirm_failures_log_error_details(self) -> None:
        """리뷰 게시 reconcile 실패와 confirm_external_execution 실패 시 추적 로그 기록 확인"""
        execution = ExternalExecution(
            execution_id="exec-1",
            state="needs_check",
            external_id=None,
        )

        with patch.object(
            publication_service,
            "sync_pull_request_review",
            side_effect=ValueError("raw-reconcile-secret-text"),
        ):
            with self.assertRaises(GitHubReviewPublicationError) as caught:
                publication_service.publish_review_report(
                    task_id="task-pub-1",
                    project_id="sample-repo",
                    pull_number=12,
                    target_repo_id=101,
                    installation_id=202,
                    base_sha="a" * 40,
                    head_sha="b" * 40,
                    report_markdown="# review",
                    execution=execution,
                )
        self.assertEqual(caught.exception.code, "github_publish_unconfirmed")
        reconcile_log = next(
            r for r in self.handler.records if r["event"] == "review_publication_reconcile_failed"
        )
        self.assertEqual(reconcile_log["error_type"], "ValueError")
        self.assertEqual(reconcile_log["publication_error"], "github_publish_unconfirmed")
        self.assertNotIn("raw-reconcile-secret-text", "\n".join(self.handler.raw_messages))

        self.handler.records.clear()
        self.handler.raw_messages.clear()
        with (
            patch.object(
                publication_service,
                "sync_pull_request_review",
                return_value=("rev-99", "https://github.com/org/repo/pull/12#pullrequestreview-99"),
            ),
            patch.object(publication_service, "confirm_external_execution", return_value=False),
        ):
            with self.assertRaises(GitHubReviewPublicationError) as caught_confirm:
                publication_service.publish_review_report(
                    task_id="task-pub-2",
                    project_id="sample-repo",
                    pull_number=12,
                    target_repo_id=101,
                    installation_id=202,
                    base_sha="a" * 40,
                    head_sha="b" * 40,
                    report_markdown="# review",
                    execution=ExternalExecution(execution_id="exec-2", state="reserved", external_id=None),
                )
        self.assertEqual(caught_confirm.exception.code, "github_publish_unconfirmed")
        confirm_log = next(
            r for r in self.handler.records if r["event"] == "review_publication_confirm_failed"
        )
        self.assertEqual(confirm_log["task_id"], "task-pub-2")
        self.assertEqual(confirm_log["operation"], "confirm_external_execution")


class OperationalLoggingDbFlowTests(unittest.TestCase):
    """PM 계획·정기 리서치·권한 결정의 상태 변경과 로그 이벤트 DB 통합 검증"""

    def setUp(self) -> None:
        self._stack = ExitStack()
        self.addCleanup(self._stack.close)
        temp_dir = self._stack.enter_context(tempfile.TemporaryDirectory())
        db_path = pathlib.Path(temp_dir) / "logging_test.db"
        self.engine = create_engine(f"sqlite:///{db_path.as_posix()}", connect_args={"autocommit": False})
        event.listen(self.engine, "connect", database.enable_foreign_keys)
        self._stack.callback(self.engine.dispose)

        for module in (
            database,
            command_runner,
            external_execution_repository,
            permission_repository,
            plan_repository,
            research_schedule_repository,
            research_scheduler,
            review_publication_repository,
            task_leases,
            task_repository,
        ):
            self._stack.enter_context(patch.object(module, "engine", self.engine))

        alembic_config = AlembicConfig(str(BACKEND_DIR / "alembic.ini"))
        alembic_config.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
        alembic_command.upgrade(alembic_config, "head")

        self._previous_handlers = list(operational_log.logger.handlers)
        self._previous_level = operational_log.logger.level
        self._previous_disabled = operational_log.logger.disabled
        self._previous_propagate = operational_log.logger.propagate
        self.handler = _MemoryLogHandler()
        operational_log.logger.handlers[:] = [self.handler]
        operational_log.logger.setLevel(logging.INFO)
        operational_log.logger.disabled = False
        operational_log.logger.propagate = False

    def tearDown(self) -> None:
        operational_log.logger.handlers[:] = self._previous_handlers
        operational_log.logger.setLevel(self._previous_level)
        operational_log.logger.disabled = self._previous_disabled
        operational_log.logger.propagate = self._previous_propagate

    def test_permission_decision_rolls_back_when_history_write_fails(self) -> None:
        """권한 승인 이력 쓰기에 실패하면 결정·권한·작업이 모두 롤백되고 재시도가 한 번만 반영되는지 확인"""
        repo_id = 123
        request_reason = "fixture-private-permission-reason"
        access_token = "fixture-session-access-token"
        task_id = task_repository.create_review_task(repo_id, 42, permission_mode="B")
        with self.engine.begin() as connection:
            claimed = claim_review_task(connection, task_id)
        assert claimed is not None
        request_id = permission_repository.request_review_permission(
            task_id,
            lease_token=claimed.lease_token,
            tool_action="github.read_pull_request_diff",
            resource_repo_id=repo_id,
            reason=request_reason,
        )
        assert request_id is not None

        # 권한·작업 상태를 쓴 뒤 마지막 이력 저장만 실패시켜 같은 트랜잭션의 원자성 확인
        with self.engine.begin() as connection:
            connection.execute(text("""
                CREATE TRIGGER reject_permission_history BEFORE INSERT ON task_status_history
                WHEN NEW.previous_status = 'waiting_approval' AND NEW.status = 'queued'
                BEGIN
                    SELECT RAISE(ABORT, 'fixture permission history failed');
                END
            """))

        decision_state = text("""
            SELECT tasks.status AS task_status, requests.status AS request_status, requests.decided_at,
                (SELECT COUNT(*) FROM task_grants WHERE request_id = requests.request_id) AS grant_count
            FROM permission_requests AS requests
            JOIN tasks ON tasks.task_id = requests.task_id
            WHERE requests.request_id = :request_id
        """)
        task_history = text("SELECT status FROM task_status_history WHERE task_id = :task_id ORDER BY rowid")
        session = GitHubSession(
            session_id="fixture-permission-session",
            access_token=access_token,
            login="admin",
            expires_at=monotonic() + 3600,
        )
        client = TestClient(app)
        self.addCleanup(client.close)
        path = f"/api/tasks/{task_id}/permission-requests/{request_id}"
        headers = {"X-Office-Action": "task-permission-decision"}
        decision = {"decision": "approved"}
        with patch.dict(app.dependency_overrides, {require_github_session: lambda: session}):
            with self.assertRaisesRegex(IntegrityError, "fixture permission history failed"):
                client.patch(path, headers=headers, json=decision)

            with self.engine.begin() as connection:
                state = connection.execute(decision_state, {"request_id": request_id}).one()
                history = connection.execute(task_history, {"task_id": task_id}).scalars().all()
                connection.execute(text("DROP TRIGGER reject_permission_history"))
            self.assertEqual(tuple(state), ("waiting_approval", "pending", None, 0))
            self.assertEqual(history, ["queued", "running", "waiting_approval"])
            self.assertNotIn("permission_request_decided", [record["event"] for record in self.handler.records])

            self.assertEqual(client.patch(path, headers=headers, json=decision).status_code, 204)
            self.assertEqual(client.patch(path, headers=headers, json=decision).status_code, 409)

        with self.engine.connect() as connection:
            state = connection.execute(decision_state, {"request_id": request_id}).one()
            history = connection.execute(task_history, {"task_id": task_id}).scalars().all()
        self.assertEqual((state.task_status, state.request_status, state.grant_count), ("queued", "approved", 1))
        self.assertIsNotNone(state.decided_at)
        self.assertEqual(history, ["queued", "running", "waiting_approval", "queued"])

        events = [record for record in self.handler.records if record["event"] == "permission_request_decided"]
        self.assertEqual([(record["task_id"], record["status"]) for record in events], [(task_id, "approved")])
        raw_logs = "\n".join(self.handler.raw_messages)
        self.assertNotIn(request_reason, raw_logs)
        self.assertNotIn(access_token, raw_logs)
        self.assertNotIn("fixture permission history failed", raw_logs)

    def test_pm_plan_generation_and_completion_emit_logs_without_instruction_text(self) -> None:
        """PM 하위 계획 생성·완료 로그 기록 및 사용자 명령 본문 비노출 검증"""
        secret_instruction = "CONFIDENTIAL-USER-INSTRUCTION-TEXT-42"
        pm_task_id = task_repository.create_command_task(
            role_id="pm",
            routing_mode="orchestrated",
            instruction=secret_instruction,
            target_repo_id=None,
        )
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE tasks SET status = 'running', lease_token = 'pm-lease', "
                    "lease_expires_at = unixepoch() + 600 WHERE task_id = :task_id"
                ),
                {"task_id": pm_task_id},
            )

        roles = (
            AgentRole(role_id="pm", label="PM", max_parallel_runs=1, seats=[AgentSeat(seat_id="office-upper-top-center", appearance=0)]),
            AgentRole(role_id="planner", label="Planner", max_parallel_runs=1, seats=[AgentSeat(seat_id="office-upper-row-1-left", appearance=1)]),
        )
        models = RoleModels(primary=ModelReference(provider="nvidia", model_id="pm-model"))
        claimed = command_runner.ClaimedCommandExecution(
            role_id="pm",
            role=roles[0],
            roles=roles,
            task=ClaimedCommandTask(
                task_id=pm_task_id,
                parent_task_id=None,
                routing_mode="orchestrated",
                instruction=secret_instruction,
                lease_token="pm-lease",
            ),
            prerequisites=(),
            model_runner=TaskModelRunner(pm_task_id, "pm-lease", models, SchedulerSettings(max_concurrent_tasks=4)),
        )
        plan_json = json.dumps({
            "steps": [
                {
                    "step_key": "step-1",
                    "role_id": "planner",
                    "instruction": "기획 초안 작성",
                    "depends_on": [],
                }
            ]
        })

        with patch.object(command_runner, "complete_model_text", return_value=plan_json):
            returned_id, status = command_runner.execute_claimed_command_task(claimed)

        self.assertEqual(returned_id, pm_task_id)
        self.assertEqual(status, "waiting_children")
        events = [record["event"] for record in self.handler.records]
        self.assertIn("external_request_started", events)
        self.assertIn("external_request_completed", events)
        self.assertIn("pm_plan_created", events)
        plan_trace = next(r for r in self.handler.records if r["event"] == "external_request_completed")
        self.assertEqual(plan_trace["operation"], "generate_pm_plan")

        plan_steps = plan_repository.read_task_plan(pm_task_id)
        assert plan_steps is not None and len(plan_steps) == 1
        child_id = str(plan_steps[0].task_id)
        with self.engine.begin() as connection:
            connection.execute(
                text("UPDATE tasks SET status = 'completed', result_markdown = '완료' WHERE task_id = :task_id"),
                {"task_id": child_id},
            )
            plan_repository.advance_task_plan(connection, pm_task_id)

        completed_log = next(r for r in self.handler.records if r["event"] == "pm_plan_completed")
        self.assertEqual(completed_log["task_id"], pm_task_id)
        self.assertEqual(completed_log["status"], "completed")
        self.assertNotIn(secret_instruction, "\n".join(self.handler.raw_messages))

    def test_research_scheduler_and_retry_emit_structured_logs_without_instruction(self) -> None:
        """정기 리서치 재시도 트랜잭션 롤백, 운영 로그 기록 및 조사 내용 비노출 검증"""
        secret_topic = "SECRET-RESEARCH-TOPIC-KEYWORD-77"
        now = datetime.now(UTC) + timedelta(minutes=2)
        local_time = (now + timedelta(hours=9)).strftime("%H:%M")
        schedule = research_schedule_repository.create_research_schedule(
            ResearchScheduleRequest(
                instruction=secret_topic,
                time_mode="start_at",
                local_time=local_time,
                utc_offset_minutes=540,
                max_retries=2,
            )
        )

        created = research_scheduler.enqueue_due_research_runs(now=now + timedelta(seconds=30))
        self.assertEqual(created, 1)

        enqueued = next(r for r in self.handler.records if r["event"] == "research_run_enqueued")
        self.assertEqual(enqueued["schedule_id"], str(schedule.schedule_id))
        self.assertEqual(enqueued["role_id"], "researcher")
        task_id = str(enqueued["task_id"])

        with self.engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE tasks SET status = 'running', lease_token = 'res-lease', "
                    "lease_expires_at = unixepoch() + 600 WHERE task_id = :task_id"
                ),
                {"task_id": task_id},
            )
            connection.execute(text("""
                CREATE TRIGGER reject_research_attempt BEFORE INSERT ON research_run_attempts
                BEGIN
                    SELECT RAISE(ABORT, 'attempt record failed');
                END
            """))

        with self.assertRaisesRegex(IntegrityError, "attempt record failed"):
            with self.engine.begin() as connection:
                research_retry_repository.finish_research_attempt(
                    connection, task_id, lease_token="res-lease", result_markdown=None,
                    error_code="upstream_timeout", retryable=True,
                )

        with self.engine.begin() as connection:
            state = connection.execute(
                text("""
                    SELECT task.status, task.lease_token, run.attempt_count, run.next_retry_at
                    FROM tasks AS task
                    JOIN research_schedule_runs AS run ON run.task_id = task.task_id
                    WHERE task.task_id = :task_id
                """), {"task_id": task_id},
            ).one()
            retries = connection.execute(
                text("SELECT count(*) FROM task_status_history WHERE task_id = :task_id AND status = 'waiting_retry'"),
                {"task_id": task_id},
            ).scalar_one()
            self.assertEqual(tuple(state), ("running", "res-lease", 0, None))
            self.assertEqual(retries, 0)
            connection.execute(text("DROP TRIGGER reject_research_attempt"))
            outcome = research_retry_repository.finish_research_attempt(
                connection,
                task_id,
                lease_token="res-lease",
                result_markdown=None,
                error_code="upstream_timeout",
                retryable=True,
            )

        self.assertEqual(outcome, "waiting_retry")
        retry_log = next(r for r in self.handler.records if r["event"] == "research_retry_scheduled")
        self.assertEqual(retry_log["task_id"], task_id)
        self.assertEqual(retry_log["attempt"], 1)
        self.assertEqual(retry_log["status"], "waiting_retry")
        self.assertEqual(retry_log["error_code"], "upstream_timeout")
        session = GitHubSession("fixture-ops-session", "fixture-ops-token", "admin", monotonic() + 60)
        with (
            patch.object(operations_router, "engine", self.engine),
            patch.object(app, "dependency_overrides", {require_github_session: lambda: session}),
            TestClient(app) as client,
        ):
            response = client.get("/api/operations/status")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["research_retry"], {"waiting": 1, "next_retry_at": retry_log["retry_at"]})
        self.assertNotIn(task_id, response.text)
        self.assertNotIn(secret_topic, "\n".join(self.handler.raw_messages))


if __name__ == "__main__":
    unittest.main()
