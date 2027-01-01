"""통합 워커(unified_worker) 공정 라운드로빈·병렬 실행·좌석 비중복·그레이스풀 셧다운 검증 테스트

실행 명령(backend 디렉토리 기준):
    uv run python -m unittest tests/test_unified_worker.py -v
"""

from __future__ import annotations

import json
import logging
import pathlib
import shutil
import sys
import tempfile
import threading
import unittest
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import IntegrityError

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core import database as app_database, operational_log  # noqa: E402
from app.modules.agents.agent_settings import AgentRole, AgentSeat, AgentSettings  # noqa: E402
from app.infrastructure.llm import provider_secrets  # noqa: E402
from app.core.operational_log import worker_run_id  # noqa: E402
from app.modules.projects.repository_settings import AllowedRepository  # noqa: E402
from app.modules.providers.provider_settings import ModelReference, RoleModels  # noqa: E402
from app.modules.tasks import task_repository  # noqa: E402
from app.modules.reviews import review_runner  # noqa: E402
from app.modules.scheduling import research_schedule_repository  # noqa: E402
from app.modules.scheduling import research_scheduler  # noqa: E402
from app.modules.tasks import command_runner, runtime_execution  # noqa: E402
from app.workers import command_worker, review_worker, task_leases, unified_dispatch, unified_worker  # noqa: E402
from app.modules.scheduling.research_schedule_repository import ResearchScheduleRequest  # noqa: E402
from app.modules.scheduling.scheduler_settings import SchedulerSettings  # noqa: E402
from app.workers.task_leases import read_leased_office_seats  # noqa: E402


REPO_ID = 7101
INSTALLATION_ID = 8102
PROJECT_ID = "unified-test-project"


class _MemoryLogHandler(logging.Handler):
    """운영 로거 출력 JSON 레코드를 메모리 목록으로 수집하는 테스트 핸들러"""

    def __init__(self) -> None:
        super().__init__()
        self.records: list[dict[str, object]] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(json.loads(record.getMessage()))


class UnifiedWorkerTests(unittest.TestCase):
    """단일 스레드 풀 통합 워커의 공정성·병렬성·좌석 비중복·종료 드레인·호환성 테스트"""

    _template_dir: tempfile.TemporaryDirectory[str]
    _template_db: pathlib.Path

    @classmethod
    def setUpClass(cls) -> None:
        cls._template_dir = tempfile.TemporaryDirectory()
        cls._template_db = pathlib.Path(cls._template_dir.name) / "unified_template.sqlite3"
        config = AlembicConfig(str(BACKEND_DIR / "alembic.ini"))
        config.set_main_option("sqlalchemy.url", f"sqlite:///{cls._template_db.as_posix()}")
        alembic_command.upgrade(config, "head")

    @classmethod
    def tearDownClass(cls) -> None:
        cls._template_dir.cleanup()

    def setUp(self) -> None:
        self._stack = ExitStack()
        self.addCleanup(self._stack.close)

        self._tmpdir = self._stack.enter_context(tempfile.TemporaryDirectory())
        self._db_path = pathlib.Path(self._tmpdir) / "unified.sqlite3"
        shutil.copyfile(self._template_db, self._db_path)

        self.test_engine = create_engine(
            f"sqlite+pysqlite:///{self._db_path.as_posix()}",
            connect_args={"autocommit": False, "check_same_thread": False},
        )
        event.listen(self.test_engine, "connect", app_database.enable_foreign_keys)
        self._stack.callback(self.test_engine.dispose)

        # 구독형 런타임 레인의 만료 복구도 동일한 임시 SQLite에서 수행
        for module in (
            app_database,
            command_runner,
            research_schedule_repository,
            research_scheduler,
            review_runner,
            runtime_execution,
            task_leases,
            task_repository,
        ):
            self._stack.enter_context(patch.object(module, "engine", self.test_engine))

        empty_secrets = pathlib.Path(self._tmpdir) / "providers.env"
        empty_secrets.write_text("NVIDIA_API_KEY=fake-nvidia-key\n", encoding="utf-8")
        self._stack.enter_context(patch.object(provider_secrets, "PROVIDER_SECRETS_PATH", empty_secrets))

        self._previous_handlers = list(operational_log.logger.handlers)
        self._previous_level = operational_log.logger.level
        self._previous_disabled = operational_log.logger.disabled
        self._previous_propagate = operational_log.logger.propagate
        self.log_handler = _MemoryLogHandler()
        operational_log.logger.handlers[:] = [self.log_handler]
        operational_log.logger.setLevel(logging.INFO)
        operational_log.logger.disabled = False
        operational_log.logger.propagate = False
        self._stack.callback(self._restore_logger)

        self.agents = AgentSettings(
            roles=[
                AgentRole(
                    role_id="pm",
                    label="PM",
                    max_parallel_runs=1,
                    seats=[AgentSeat(seat_id="office-upper-top-center", appearance=0)],
                ),
                AgentRole(
                    role_id="planner",
                    label="Planner",
                    max_parallel_runs=2,
                    seats=[
                        AgentSeat(seat_id="office-upper-row-1-left", appearance=1),
                        AgentSeat(seat_id="office-upper-row-2-left", appearance=2),
                    ],
                ),
                AgentRole(
                    role_id="researcher",
                    label="Researcher",
                    max_parallel_runs=2,
                    seats=[
                        AgentSeat(seat_id="office-upper-row-1-right", appearance=3),
                        AgentSeat(seat_id="office-upper-row-2-right", appearance=4),
                    ],
                ),
                AgentRole(
                    role_id="developer",
                    label="Developer",
                    max_parallel_runs=2,
                    seats=[
                        AgentSeat(seat_id="office-lower-row-1-left", appearance=5),
                        AgentSeat(seat_id="office-lower-row-1-right", appearance=6),
                    ],
                ),
            ]
        )
        self.repo = AllowedRepository(
            project_id=PROJECT_ID,
            repo_id=REPO_ID,
            installation_id=INSTALLATION_ID,
            review_publish_mode="internal",
        )
        self.models = RoleModels(primary=ModelReference(provider="nvidia", model_id="test/unified-model"))

    def _restore_logger(self) -> None:
        operational_log.logger.handlers[:] = self._previous_handlers
        operational_log.logger.setLevel(self._previous_level)
        operational_log.logger.disabled = self._previous_disabled
        operational_log.logger.propagate = self._previous_propagate

    def _read_seat_id(self, task_id: str) -> str:
        with self.test_engine.connect() as connection:
            raw_seat = connection.execute(
                text("SELECT lease_seat FROM tasks WHERE task_id = :task_id"),
                {"task_id": task_id},
            ).scalar_one()
        return json.loads(raw_seat)["seat_id"]

    def test_claimer_round_robin_fairness_across_review_and_roles(self) -> None:
        """전역 한도 내에서 리뷰·Planner·Researcher 대기열이 독점 없이 공정 라운드로빈으로 점유됨"""
        scheduler = SchedulerSettings(max_concurrent_tasks=3)
        for pr_number in (10, 11):
            task_repository.create_review_task(REPO_ID, pr_number)
        for index in range(2):
            task_repository.create_command_task(
                role_id="planner",
                routing_mode="direct",
                instruction=f"기획 작업 {index}",
                target_repo_id=None,
            )
            task_repository.create_command_task(
                role_id="researcher",
                routing_mode="direct",
                instruction=f"리서치 작업 {index}",
                target_repo_id=None,
            )

        with (
            patch.object(unified_dispatch, "load_agent_settings", return_value=self.agents),
            patch.object(review_runner, "load_scheduler_settings", return_value=scheduler),
            patch.object(review_runner, "load_agent_settings", return_value=self.agents),
            patch.object(review_runner, "load_allowed_repositories", return_value={PROJECT_ID: self.repo}),
            patch.object(review_runner, "resolve_role_models", return_value=self.models),
            patch.object(command_runner, "load_scheduler_settings", return_value=scheduler),
            patch.object(command_runner, "load_agent_settings", return_value=self.agents),
            patch.object(command_runner, "resolve_role_models", return_value=self.models),
            patch.object(command_runner, "enqueue_due_research_runs", return_value=0),
        ):
            claimer = unified_worker.UnifiedTaskClaimer()
            first = claimer.claim_next()
            second = claimer.claim_next()
            third = claimer.claim_next()
            fourth = claimer.claim_next()

        assert first is not None and second is not None and third is not None
        self.assertEqual(first.kind, "review")
        self.assertEqual(second.kind, "command")
        assert second.command is not None
        self.assertEqual(second.command.role_id, "planner")
        self.assertEqual(third.kind, "command")
        assert third.command is not None
        self.assertEqual(third.command.role_id, "researcher")
        # 전역 한도 3건에 도달해 4번째 점유는 대기
        self.assertIsNone(fourth)

    def test_watch_unified_tasks_parallel_execution_seat_uniqueness_and_run_id(self) -> None:
        """단일 스레드 풀에서 리뷰·다중 역할 명령·정기 리서치가 병렬 실행되며 좌석 비중복과 run_id 전파 유지"""
        scheduler = SchedulerSettings(max_concurrent_tasks=4)
        review_ids = [task_repository.create_review_task(REPO_ID, pr) for pr in (21, 22)]
        planner_ids = [
            task_repository.create_command_task(
                role_id="planner",
                routing_mode="direct",
                instruction=f"기획 {index}",
                target_repo_id=None,
            )
            for index in range(2)
        ]
        dev_cmd_id = task_repository.create_command_task(
            role_id="developer",
            routing_mode="direct",
            instruction="개발자 직접 질의",
            target_repo_id=None,
        )

        # 정기 리서치 예약 1건이 도래해 통합 워커 폴링 중 자동 등록·완료되는지 함께 검증
        now = datetime.now(UTC) - timedelta(seconds=10)
        local_time = (now + timedelta(hours=9)).strftime("%H:%M")
        schedule = research_schedule_repository.create_research_schedule(
            ResearchScheduleRequest(
                instruction="정기 동향 조사",
                time_mode="start_at",
                local_time=local_time,
                utc_offset_minutes=540,
            )
        )
        # 예약 생성 시각을 1분 전으로 보정해 즉시 도래 상태로 설정
        with self.test_engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE research_schedules SET created_at = datetime('now', '-5 minutes') "
                    "WHERE schedule_id = :schedule_id"
                ),
                {"schedule_id": str(schedule.schedule_id)},
            )

        expected_total = len(review_ids) + len(planner_ids) + 1 + 1
        stop = threading.Event()
        lock = threading.Lock()
        active_seats: dict[str, str] = {}
        duplicate_seat_detected = False
        max_global_active = 0
        seen_run_ids: list[str | None] = []
        done_count = 0

        def enter_active(task_id: str) -> None:
            nonlocal duplicate_seat_detected, max_global_active
            seat_id = self._read_seat_id(task_id)
            with lock:
                seen_run_ids.append(worker_run_id.get())
                if seat_id in active_seats.values():
                    duplicate_seat_detected = True
                active_seats[task_id] = seat_id
                max_global_active = max(max_global_active, len(active_seats))

        def leave_active(task_id: str) -> None:
            with lock:
                active_seats.pop(task_id, None)

        def mark_finished() -> None:
            nonlocal done_count
            with lock:
                done_count += 1
                if done_count >= expected_total:
                    stop.set()

        def fake_run_claimed_review(task, _project_id, *, model_runner) -> str:
            enter_active(task.task_id)
            try:
                threading.Event().wait(0.08)
            finally:
                leave_active(task.task_id)
            with self.test_engine.begin() as connection:
                task_repository.finish_review_task(
                    connection,
                    task.task_id,
                    lease_token=task.lease_token,
                    result_markdown="통합 리뷰 완료",
                    error_code=None,
                )
            mark_finished()
            return "completed"

        def fake_complete_model_text(
            _provider_id: str,
            _model_id: str,
            _messages,
            *,
            max_tokens: int,
            timeout_seconds: float | None = None,
            direct: bool = False,
            task_id: str | None = None,
        ) -> str:
            assert task_id is not None
            enter_active(task_id)
            try:
                threading.Event().wait(0.08)
            finally:
                leave_active(task_id)
            return "통합 명령 완료"

        original_cmd_execute = command_runner.execute_claimed_command_task

        def tracked_cmd_execute(claimed: command_runner.ClaimedCommandExecution) -> tuple[str, str]:
            result = original_cmd_execute(claimed)
            mark_finished()
            return result

        with (
            patch.object(unified_dispatch, "load_agent_settings", return_value=self.agents),
            patch.object(review_runner, "load_scheduler_settings", return_value=scheduler),
            patch.object(review_runner, "load_agent_settings", return_value=self.agents),
            patch.object(review_runner, "load_allowed_repositories", return_value={PROJECT_ID: self.repo}),
            patch.object(review_runner, "resolve_role_models", return_value=self.models),
            patch.object(review_runner, "_run_claimed_review_task", side_effect=fake_run_claimed_review),
            patch.object(command_runner, "load_scheduler_settings", return_value=scheduler),
            patch.object(command_runner, "load_agent_settings", return_value=self.agents),
            patch.object(command_runner, "resolve_role_models", return_value=self.models),
            patch.object(command_runner, "complete_model_text", side_effect=fake_complete_model_text),
            patch.object(unified_dispatch, "execute_claimed_command_task", side_effect=tracked_cmd_execute),
        ):
            exit_code = unified_worker.watch_unified_tasks(
                max_workers=6,
                poll_interval_seconds=0.02,
                stop_event=stop,
            )

        self.assertEqual(exit_code, 0)
        self.assertFalse(duplicate_seat_detected)
        self.assertGreaterEqual(max_global_active, 2)
        self.assertLessEqual(max_global_active, 4)
        self.assertEqual(len(seen_run_ids), expected_total)
        self.assertTrue(all(run_id is not None for run_id in seen_run_ids))
        self.assertEqual(len(set(seen_run_ids)), 1)
        self.assertEqual(read_leased_office_seats(), [])

        with self.test_engine.connect() as connection:
            rows = dict(connection.execute(text("SELECT task_id, status FROM tasks")).all())
        self.assertEqual(len(rows), expected_total)
        for task_id in [*review_ids, *planner_ids, dev_cmd_id]:
            self.assertEqual(rows[task_id], "completed")
        self.assertTrue(all(status == "completed" for status in rows.values()))

    def test_watch_unified_tasks_graceful_shutdown_drains_in_flight(self) -> None:
        """종료 이벤트 수신 시 진행 중 작업은 끝까지 완료하고 미점유 대기 작업은 큐에 보존"""
        scheduler = SchedulerSettings(max_concurrent_tasks=1)
        first_id = task_repository.create_command_task(
            role_id="planner",
            routing_mode="direct",
            instruction="진행 중 작업",
            target_repo_id=None,
        )
        second_id = task_repository.create_command_task(
            role_id="planner",
            routing_mode="direct",
            instruction="대기 보존 작업",
            target_repo_id=None,
        )
        # 동일 초에 생성된 UUID 정렬 순서에 무관하게 first_id가 먼저 점유되도록 우선순위 지정
        task_repository.update_queued_task_priority(first_id, 10)

        started = threading.Event()
        release = threading.Event()
        stop = threading.Event()

        def slow_complete(_provider, _model, _messages, **_kwargs) -> str:
            started.set()
            self.assertTrue(release.wait(timeout=3.0))
            return "드레인 완료"

        def trigger_stop() -> None:
            self.assertTrue(started.wait(timeout=3.0))
            stop.set()
            threading.Event().wait(0.05)
            release.set()

        stopper = threading.Thread(target=trigger_stop)
        stopper.start()
        try:
            with (
                patch.object(unified_dispatch, "load_agent_settings", return_value=self.agents),
                patch.object(command_runner, "load_scheduler_settings", return_value=scheduler),
                patch.object(command_runner, "load_agent_settings", return_value=self.agents),
                patch.object(command_runner, "resolve_role_models", return_value=self.models),
            ):
                with patch.object(command_runner, "complete_model_text", side_effect=slow_complete):
                    exit_code = unified_worker.watch_unified_tasks(
                        roles=("planner",),
                        include_reviews=False,
                        max_workers=2,
                        poll_interval_seconds=0.02,
                        stop_event=stop,
                    )
        finally:
            stopper.join(timeout=3.0)

        self.assertEqual(exit_code, 0)
        with self.test_engine.connect() as connection:
            statuses = dict(connection.execute(text("SELECT task_id, status FROM tasks")).all())
        self.assertEqual(statuses[first_id], "completed")
        self.assertEqual(statuses[second_id], "queued")


    def test_expired_command_claim_rolls_back_recovery_and_rejects_late_result(self) -> None:
        """실패한 점유의 만료 복구를 롤백하고 재점유 이전 토큰의 결과 저장을 차단"""
        task_id = task_repository.create_command_task(
            role_id="planner", routing_mode="direct", instruction="임대 교체 검증",
            target_repo_id=None, web_search_mode="off",
        )
        with (
            patch.object(command_runner, "load_scheduler_settings", return_value=SchedulerSettings()),
            patch.object(command_runner, "load_agent_settings", return_value=self.agents),
            patch.object(command_runner, "resolve_role_models", return_value=self.models),
        ):
            previous = command_runner.claim_next_command_execution(role_id="planner")
            assert previous is not None
            active: command_runner.ClaimedCommandExecution | None = None

            def complete_after_reclaim(*_args: object, **_kwargs: object) -> str:
                """기존 실행의 응답 도착 전에 임대 만료·복구·새 점유 재현"""
                nonlocal active
                with self.test_engine.begin() as connection:
                    connection.execute(
                        text("UPDATE tasks SET lease_expires_at = unixepoch() WHERE task_id = :task_id"),
                        {"task_id": task_id},
                    )

                with patch.object(command_runner, "claim_next_command_task", side_effect=RuntimeError("claim failed")):
                    with self.assertRaisesRegex(RuntimeError, "claim failed"):
                        command_runner.claim_next_command_execution(role_id="planner")
                with self.test_engine.connect() as connection:
                    state = connection.execute(
                        text("SELECT status, lease_token FROM tasks WHERE task_id = :task_id"),
                        {"task_id": task_id},
                    ).one()
                self.assertEqual(tuple(state), ("running", previous.task.lease_token))
                self.assertFalse(any(record["event"] == "task_requeued" for record in self.log_handler.records))

                active = command_runner.claim_next_command_execution(role_id="planner")
                return "늦은 결과"

            with patch.object(command_runner, "complete_model_text", side_effect=complete_after_reclaim):
                with self.assertRaises(task_leases.TaskLeaseLostError):
                    command_runner.execute_claimed_command_task(previous)
            assert active is not None
            self.assertEqual(active.task.task_id, task_id)
            self.assertNotEqual(active.task.lease_token, previous.task.lease_token)
            with patch.object(command_runner, "complete_model_text", return_value="새 임대 결과"):
                self.assertEqual(command_runner.execute_claimed_command_task(active), (task_id, "completed"))

        with self.test_engine.connect() as connection:
            history = connection.execute(
                text("SELECT status FROM task_status_history WHERE task_id = :task_id ORDER BY rowid"),
                {"task_id": task_id},
            ).scalars().all()
            result = connection.execute(
                text("SELECT result_markdown FROM tasks WHERE task_id = :task_id"), {"task_id": task_id},
            ).scalar_one()
        self.assertEqual(history, ["queued", "running", "queued", "running", "completed"])
        self.assertEqual(result, "새 임대 결과")
        self.assertEqual(sum(record["event"] == "task_requeued" for record in self.log_handler.records), 1)

    def test_command_result_and_parent_plan_rollback_together(self) -> None:
        """부모 계획 상태 기록이 실패하면 하위 결과·임대·완료 이력도 함께 롤백"""
        parent_id = task_repository.create_command_task(
            role_id="pm", routing_mode="orchestrated", instruction="하위 단계 실행",
            target_repo_id=None, web_search_mode="off",
        )
        plan_json = json.dumps({
            "steps": [{"step_key": "step-1", "role_id": "planner", "instruction": "한 단계 실행", "depends_on": []}]
        })
        with (
            patch.object(command_runner, "load_scheduler_settings", return_value=SchedulerSettings()),
            patch.object(command_runner, "load_agent_settings", return_value=self.agents),
            patch.object(command_runner, "resolve_role_models", return_value=self.models),
            patch.object(command_runner, "complete_model_text", side_effect=[plan_json, "중간 결과", "최종 결과"]),
        ):
            self.assertEqual(command_runner.run_next_command_task(role_id="pm"), (parent_id, "waiting_children"))
            active = command_runner.claim_next_command_execution(role_id="planner")
            assert active is not None
            child_id = active.task.task_id
            with self.test_engine.begin() as connection:
                connection.execute(text("""
                    CREATE TRIGGER reject_parent_completion BEFORE INSERT ON task_status_history
                    WHEN NEW.previous_status = 'waiting_children' AND NEW.status = 'completed'
                    BEGIN
                        SELECT RAISE(ABORT, 'parent history failed');
                    END
                """))
            with self.assertRaisesRegex(IntegrityError, "parent history failed"):
                command_runner.execute_claimed_command_task(active)

            with self.test_engine.begin() as connection:
                tasks = connection.execute(text(
                    "SELECT task_id, status, lease_token, result_markdown FROM tasks"
                )).all()
                statuses = connection.execute(
                    text("SELECT status FROM task_status_history WHERE task_id = :child_id ORDER BY rowid"),
                    {"child_id": child_id},
                ).scalars().all()
                connection.execute(text("DROP TRIGGER reject_parent_completion"))
            self.assertCountEqual(tasks, [
                (parent_id, "waiting_children", None, None),
                (child_id, "running", active.task.lease_token, None),
            ])
            self.assertEqual(statuses[-1], "running")
            self.assertEqual(command_runner.execute_claimed_command_task(active), (child_id, "completed"))

        with self.test_engine.connect() as connection:
            rows = connection.execute(text("SELECT status, result_markdown FROM tasks")).all()
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(row.status == "completed" and "최종 결과" in row.result_markdown for row in rows))

    def test_missing_repos_config_skips_review_lane_without_stopping_commands(self) -> None:
        """config/repos.yaml 미존재 시 리뷰 레인만 1회 로그 후 건너뛰고 역할 명령은 정상 처리"""
        scheduler = SchedulerSettings(max_concurrent_tasks=2)
        cmd_id = task_repository.create_command_task(
            role_id="planner",
            routing_mode="direct",
            instruction="저장소 설정 없이 실행되는 명령",
            target_repo_id=None,
        )

        with (
            patch.object(unified_dispatch, "load_agent_settings", return_value=self.agents),
            patch.object(review_runner, "load_scheduler_settings", return_value=scheduler),
            patch.object(review_runner, "load_agent_settings", return_value=self.agents),
            patch.object(review_runner, "resolve_role_models", return_value=self.models),
            patch.object(
                review_runner,
                "load_allowed_repositories",
                side_effect=FileNotFoundError("config/repos.yaml"),
            ),
            patch.object(command_runner, "load_scheduler_settings", return_value=scheduler),
            patch.object(command_runner, "load_agent_settings", return_value=self.agents),
            patch.object(command_runner, "resolve_role_models", return_value=self.models),
            patch.object(command_runner, "complete_model_text", return_value="정상 응답"),
        ):
            claimer = unified_worker.UnifiedTaskClaimer()
            claimed = claimer.claim_next()
            assert claimed is not None
            outcome = unified_worker.execute_claimed_unified_task(claimed)
            # 두 번째 폴링에서는 동일 경고 로그를 중복 기록하지 않음
            self.assertIsNone(claimer.claim_next())

        self.assertEqual(outcome, (cmd_id, "completed"))
        skipped_logs = [
            r for r in self.log_handler.records if r.get("event") == "unified_worker_lane_skipped"
        ]
        self.assertEqual(len(skipped_logs), 1)
        self.assertEqual(skipped_logs[0].get("operation"), "review")

    def test_legacy_individual_workers_remain_compatible(self) -> None:
        """기존 워커 모듈의 구현 공유 및 역할 명령 단건 실행 호환 검증"""
        from app.tasks import command_worker as legacy_command_worker
        from app.tasks import review_worker as legacy_review_worker
        from app.tasks import unified_worker as legacy_unified_worker

        self.assertIs(legacy_command_worker, command_worker)
        self.assertIs(legacy_review_worker, review_worker)
        self.assertIs(legacy_unified_worker, unified_worker)

        scheduler = SchedulerSettings(max_concurrent_tasks=2)
        cmd_id = task_repository.create_command_task(
            role_id="planner",
            routing_mode="direct",
            instruction="개별 워커 호환성 확인",
            target_repo_id=None,
        )
        with (
            patch.object(command_runner, "load_scheduler_settings", return_value=scheduler),
            patch.object(command_runner, "load_agent_settings", return_value=self.agents),
            patch.object(command_runner, "resolve_role_models", return_value=self.models),
            patch.object(command_runner, "complete_model_text", return_value="호환 완료"),
        ):
            result = command_runner.run_next_command_task(role_id="planner")

        self.assertEqual(result, (cmd_id, "completed"))


if __name__ == "__main__":
    unittest.main()
