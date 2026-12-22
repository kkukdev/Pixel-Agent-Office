"""워커 병렬 실행, 좌석 중복 방지 및 SQLite 동시성 회귀 검증 테스트.

실행 명령 (backend 디렉토리 기준):
    uv run python -m unittest discover -s tests -v
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from contextvars import ContextVar
from functools import partial
import json
import pathlib
import shutil
import signal
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, text

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core import database as app_database  # noqa: E402
from app.modules.agents.agent_settings import AgentRole, AgentSeat, AgentSettings  # noqa: E402
from app.infrastructure.llm import provider_secrets  # noqa: E402
from app.core.operational_log import worker_run_id  # noqa: E402
from app.modules.projects.repository_settings import AllowedRepository  # noqa: E402
from app.modules.providers.provider_settings import ModelReference, RoleModels  # noqa: E402
from app.modules.tasks import task_repository  # noqa: E402
from app.modules.reviews import review_runner  # noqa: E402
from app.modules.scheduling import research_schedule_repository  # noqa: E402
from app.modules.scheduling import research_scheduler  # noqa: E402
from app.modules.tasks import command_runner  # noqa: E402
from app.workers import task_leases  # noqa: E402
from app.modules.scheduling.scheduler_settings import SchedulerSettings  # noqa: E402
from app.workers.task_leases import TaskLeaseLostError, read_leased_office_seats  # noqa: E402
from app.workers.worker_loop import watch_parallel_tasks  # noqa: E402


REPO_ID = 3001
INSTALLATION_ID = 4002
PROJECT_ID = "parallel-test-project"


class WorkerLoopParallelTests(unittest.TestCase):
    def test_watch_parallel_tasks_executes_concurrently_and_preserves_run_id_context(self) -> None:
        """병렬 루프는 max_workers 범위에서 동시 실행하고 copy_context()로 run_id를 유지해야 한다."""
        isolated_var: ContextVar[str] = ContextVar("isolated_var", default="base")
        queue = ["task-1", "task-2", "task-3"]
        barrier = threading.Barrier(2, timeout=3.0)
        stop = threading.Event()
        lock = threading.Lock()
        seen_run_ids: list[str | None] = []
        seen_isolated_before: list[str] = []
        completed: list[str] = []

        def claim_next() -> str | None:
            with lock:
                return queue.pop(0) if queue else None

        def execute_claimed(item: str) -> tuple[str, str]:
            with lock:
                seen_run_ids.append(worker_run_id.get())
                seen_isolated_before.append(isolated_var.get())
            isolated_var.set(f"mutated-{item}")

            if item in ("task-1", "task-2"):
                barrier.wait()
                if item == "task-1":
                    stop.set()
                else:
                    stop.wait(timeout=3.0)

            with lock:
                completed.append(item)
            return item, "completed"

        exit_code = watch_parallel_tasks(
            "parallel-unit",
            claim_next,
            execute_claimed,
            max_workers=2,
            poll_interval_seconds=0.05,
            stop_event=stop,
        )

        self.assertEqual(exit_code, 0)
        self.assertCountEqual(completed, ["task-1", "task-2"])
        self.assertEqual(queue, ["task-3"])
        self.assertEqual(len(seen_run_ids), 2)
        self.assertTrue(all(run_id is not None for run_id in seen_run_ids))
        self.assertEqual(len(set(seen_run_ids)), 1)
        self.assertEqual(seen_isolated_before, ["base", "base"])

    def test_watch_parallel_tasks_graceful_shutdown_on_sigterm(self) -> None:
        """SIGTERM 수신 시 신규 점유를 멈추고 진행 중 작업 완료 후 정상 종료해야 한다."""
        queue = ["first", "second"]
        started = threading.Event()
        release = threading.Event()
        completed: list[str] = []

        def claim_next() -> str | None:
            return queue.pop(0) if queue else None

        def execute_claimed(item: str) -> tuple[str, str]:
            if item == "first":
                started.set()
                self.assertTrue(release.wait(timeout=3.0))
            completed.append(item)
            return item, "completed"

        def trigger_sigterm() -> None:
            self.assertTrue(started.wait(timeout=3.0))
            signal.raise_signal(signal.SIGTERM)
            threading.Event().wait(0.05)
            release.set()

        sender = threading.Thread(target=trigger_sigterm)
        sender.start()
        try:
            exit_code = watch_parallel_tasks(
                "sigterm-unit",
                claim_next,
                execute_claimed,
                max_workers=1,
                poll_interval_seconds=0.05,
            )
        finally:
            sender.join(timeout=3.0)

        self.assertEqual(exit_code, 0)
        self.assertEqual(completed, ["first"])
        self.assertEqual(queue, ["second"])

    def test_watch_parallel_tasks_recovers_from_lease_lost_and_drains_on_fatal_error(self) -> None:
        """임대 상실 예외는 계속 진행하고, 치명적 예외는 진행 중 작업을 마무리한 뒤 1을 반환해야 한다."""
        with self.subTest("TaskLeaseLostError recovery"):
            items = ["lost", "ok"]
            completed: list[str] = []
            stop = threading.Event()
            lock = threading.Lock()

            def claim_next() -> str | None:
                with lock:
                    return items.pop(0) if items else None

            def execute_claimed(item: str) -> tuple[str, str]:
                if item == "lost":
                    raise TaskLeaseLostError("임대 상실")
                with lock:
                    completed.append(item)
                stop.set()
                return item, "completed"

            rc = watch_parallel_tasks(
                "lease-unit",
                claim_next,
                execute_claimed,
                max_workers=2,
                poll_interval_seconds=0.05,
                stop_event=stop,
            )
            self.assertEqual(rc, 0)
            self.assertEqual(completed, ["ok"])

        with self.subTest("Fatal exception drains sibling task"):
            items = ["boom", "slow", "unclaimed"]
            barrier = threading.Barrier(2, timeout=3.0)
            finished: list[str] = []
            lock = threading.Lock()

            def claim_next() -> str | None:
                with lock:
                    return items.pop(0) if items else None

            def execute_claimed(item: str) -> tuple[str, str]:
                barrier.wait()
                if item == "boom":
                    raise RuntimeError("fatal failure")
                threading.Event().wait(0.08)
                with lock:
                    finished.append(item)
                return item, "completed"

            rc = watch_parallel_tasks(
                "fatal-unit",
                claim_next,
                execute_claimed,
                max_workers=2,
                poll_interval_seconds=0.05,
            )
            self.assertEqual(rc, 1)
            self.assertEqual(finished, ["slow"])
            self.assertEqual(items, ["unclaimed"])


class ParallelWorkersDbTests(unittest.TestCase):
    _template_dir: tempfile.TemporaryDirectory[str]
    _template_db: pathlib.Path

    @classmethod
    def setUpClass(cls) -> None:
        cls._template_dir = tempfile.TemporaryDirectory()
        cls._template_db = pathlib.Path(cls._template_dir.name) / "template.sqlite3"
        config = Config(str(BACKEND_DIR / "alembic.ini"))
        config.set_main_option("sqlalchemy.url", f"sqlite:///{cls._template_db.as_posix()}")
        command.upgrade(config, "head")

    @classmethod
    def tearDownClass(cls) -> None:
        cls._template_dir.cleanup()

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self._db_path = pathlib.Path(self._tmpdir.name) / "parallel.sqlite3"
        shutil.copyfile(self._template_db, self._db_path)

        self.test_engine = create_engine(
            f"sqlite+pysqlite:///{self._db_path.as_posix()}",
            connect_args={"autocommit": False, "check_same_thread": False},
        )
        event.listen(self.test_engine, "connect", app_database.enable_foreign_keys)

        self._stack = ExitStack()
        for module in (
            app_database,
            command_runner,
            research_schedule_repository,
            research_scheduler,
            review_runner,
            task_leases,
            task_repository,
        ):
            self._stack.enter_context(patch.object(module, "engine", self.test_engine))
        empty_secrets = pathlib.Path(self._tmpdir.name) / "providers.env"
        empty_secrets.write_text("", encoding="utf-8")
        self._stack.enter_context(patch.object(provider_secrets, "PROVIDER_SECRETS_PATH", empty_secrets))

        self.repo = AllowedRepository(
            project_id=PROJECT_ID,
            repo_id=REPO_ID,
            installation_id=INSTALLATION_ID,
            review_publish_mode="internal",
        )
        self.models = RoleModels(primary=ModelReference(provider="nvidia", model_id="test/parallel-model"))

    def tearDown(self) -> None:
        self._stack.close()
        self.test_engine.dispose()
        self._tmpdir.cleanup()

    def _read_seat_id(self, task_id: str) -> str:
        with self.test_engine.connect() as connection:
            raw_seat = connection.execute(
                text("SELECT lease_seat FROM tasks WHERE task_id = :task_id"),
                {"task_id": task_id},
            ).scalar_one()
        return json.loads(raw_seat)["seat_id"]

    def test_sqlite_wal_mode_synchronous_normal_and_concurrent_writes(self) -> None:
        """SQLite 연결은 WAL·NORMAL·busy_timeout=5000을 활성화하고 다중 스레드 동시 쓰기를 견뎌야 한다."""
        with self.test_engine.connect() as connection:
            journal_mode = connection.execute(text("PRAGMA journal_mode")).scalar_one()
            synchronous = connection.execute(text("PRAGMA synchronous")).scalar_one()
            busy_timeout = connection.execute(text("PRAGMA busy_timeout")).scalar_one()
            foreign_keys = connection.execute(text("PRAGMA foreign_keys")).scalar_one()

        self.assertEqual(str(journal_mode).lower(), "wal")
        self.assertEqual(synchronous, 1)
        self.assertEqual(busy_timeout, 5000)
        self.assertEqual(foreign_keys, 1)

        def create_batch(worker_index: int) -> list[str]:
            return [
                task_repository.create_command_task(
                    role_id="researcher",
                    routing_mode="direct",
                    instruction=f"동시 쓰기 {worker_index}-{offset}",
                    target_repo_id=0,
                )
                for offset in range(5)
            ]

        with ThreadPoolExecutor(max_workers=4) as executor:
            batches = list(executor.map(create_batch, range(4)))

        created_ids = [task_id for batch in batches for task_id in batch]
        self.assertEqual(len(set(created_ids)), 20)

    def test_parallel_review_worker_assigns_distinct_seats_and_respects_limits(self) -> None:
        """복수 PR 리뷰는 역할·전역 한도 내에서 서로 다른 좌석으로 동시 실행되어야 한다."""
        developer = AgentRole(
            role_id="developer",
            label="Developer",
            max_parallel_runs=2,
            seats=[
                AgentSeat(seat_id="office-lower-row-1-left", appearance=6),
                AgentSeat(seat_id="office-lower-row-1-right", appearance=9),
                AgentSeat(seat_id="office-lower-row-2-left", appearance=1),
            ],
        )
        agents = AgentSettings(roles=[developer])
        scheduler = SchedulerSettings(max_concurrent_tasks=3)

        task_ids = [
            task_repository.create_review_task(REPO_ID, pull_number, permission_mode="A")
            for pull_number in (10, 11, 12)
        ]

        barrier = threading.Barrier(2, timeout=3.0)
        stop = threading.Event()
        lock = threading.Lock()
        first_wave_seats: list[str] = []
        state = {"active": 0, "max_active": 0, "entered": 0, "done": 0}

        def fake_run_claimed_review(task, project_id, *, model_runner) -> str:
            self.assertEqual(project_id, PROJECT_ID)
            seat_id = self._read_seat_id(task.task_id)
            with lock:
                state["active"] += 1
                state["max_active"] = max(state["max_active"], state["active"])
                state["entered"] += 1
                is_first_wave = state["entered"] <= 2
                if is_first_wave:
                    first_wave_seats.append(seat_id)

            if is_first_wave:
                barrier.wait()

            with self.test_engine.begin() as connection:
                saved = task_repository.finish_review_task(
                    connection,
                    task.task_id,
                    lease_token=task.lease_token,
                    result_markdown=f"PR #{task.pull_number} 리뷰 완료",
                    error_code=None,
                )
            self.assertTrue(saved)

            with lock:
                state["active"] -= 1
                state["done"] += 1
                if state["done"] == len(task_ids):
                    stop.set()
            return "completed"

        with (
            patch.object(review_runner, "load_scheduler_settings", return_value=scheduler),
            patch.object(review_runner, "load_agent_settings", return_value=agents),
            patch.object(review_runner, "load_allowed_repositories", return_value={PROJECT_ID: self.repo}),
            patch.object(review_runner, "resolve_role_models", return_value=self.models),
            patch.object(review_runner, "_run_claimed_review_task", side_effect=fake_run_claimed_review),
        ):
            rc = watch_parallel_tasks(
                "review",
                review_runner.claim_next_review_execution,
                review_runner.execute_claimed_review_task,
                poll_interval_seconds=0.05,
                stop_event=stop,
            )

        self.assertEqual(rc, 0)
        self.assertEqual(state["max_active"], 2)
        self.assertEqual(len(set(first_wave_seats)), 2)
        self.assertEqual(read_leased_office_seats(), [])
        with self.test_engine.connect() as connection:
            statuses = dict(connection.execute(text("SELECT task_id, status FROM tasks")).all())
        self.assertEqual(statuses, {task_id: "completed" for task_id in task_ids})

    def test_parallel_command_worker_respects_role_and_model_limits_with_distinct_seats(self) -> None:
        """역할 명령 워커는 역할·모델 한도 범위에서 중복 없는 좌석으로 병렬 실행해야 한다."""
        researcher = AgentRole(
            role_id="researcher",
            label="Researcher",
            max_parallel_runs=2,
            seats=[
                AgentSeat(seat_id="office-upper-row-2-left", appearance=11),
                AgentSeat(seat_id="office-upper-row-2-right", appearance=2),
            ],
        )
        agents = AgentSettings(roles=[researcher])
        scheduler = SchedulerSettings(
            max_concurrent_tasks=4,
            provider_model_max_parallel_runs={"nvidia": {"test/parallel-model": 2}},
        )

        task_ids = [
            task_repository.create_command_task(
                role_id="researcher",
                routing_mode="direct",
                instruction=f"조사 요청 {index}",
                target_repo_id=0,
            )
            for index in range(3)
        ]

        barrier = threading.Barrier(2, timeout=3.0)
        stop = threading.Event()
        lock = threading.Lock()
        first_wave_seats: list[str] = []
        state = {"active": 0, "max_active": 0, "entered": 0, "done": 0}

        def fake_complete_model_text(
            provider_id: str,
            model_id: str,
            messages,
            *,
            max_tokens: int,
            timeout_seconds: float | None = None,
            direct: bool = False,
            task_id: str | None = None,
        ) -> str:
            assert task_id is not None
            seat_id = self._read_seat_id(task_id)
            with lock:
                state["active"] += 1
                state["max_active"] = max(state["max_active"], state["active"])
                state["entered"] += 1
                is_first_wave = state["entered"] <= 2
                if is_first_wave:
                    first_wave_seats.append(seat_id)

            if is_first_wave:
                barrier.wait()

            with lock:
                state["active"] -= 1
            return f"조사 결과 ({task_id})"

        original_execute = command_runner.execute_claimed_command_task

        def tracked_execute(claimed: command_runner.ClaimedCommandExecution) -> tuple[str, str]:
            result = original_execute(claimed)
            with lock:
                state["done"] += 1
                if state["done"] == len(task_ids):
                    stop.set()
            return result

        with (
            patch.object(command_runner, "load_scheduler_settings", return_value=scheduler),
            patch.object(command_runner, "load_agent_settings", return_value=agents),
            patch.object(command_runner, "resolve_role_models", return_value=self.models),
            patch.object(command_runner, "complete_model_text", side_effect=fake_complete_model_text),
        ):
            rc = watch_parallel_tasks(
                "command:researcher",
                partial(command_runner.claim_next_command_execution, role_id="researcher"),
                tracked_execute,
                poll_interval_seconds=0.05,
                stop_event=stop,
            )

        self.assertEqual(rc, 0)
        self.assertEqual(state["max_active"], 2)
        self.assertEqual(
            set(first_wave_seats),
            {"office-upper-row-2-left", "office-upper-row-2-right"},
        )
        self.assertEqual(read_leased_office_seats(), [])
        with self.test_engine.connect() as connection:
            rows = dict(connection.execute(text("SELECT task_id, status FROM tasks")).all())
        self.assertEqual(rows, {task_id: "completed" for task_id in task_ids})

    def test_multi_worker_concurrent_execution_enforces_global_limit_and_seat_uniqueness(self) -> None:
        """리뷰·역할 워커가 동시에 동작해도 전역 한도와 좌석 비중복 원칙을 지켜야 한다."""
        agents = AgentSettings(
            roles=[
                AgentRole(
                    role_id="developer",
                    label="Developer",
                    max_parallel_runs=2,
                    seats=[
                        AgentSeat(seat_id="office-lower-row-1-left", appearance=6),
                        AgentSeat(seat_id="office-lower-row-1-right", appearance=9),
                    ],
                ),
                AgentRole(
                    role_id="researcher",
                    label="Researcher",
                    max_parallel_runs=2,
                    seats=[
                        AgentSeat(seat_id="office-upper-row-2-left", appearance=11),
                        AgentSeat(seat_id="office-upper-row-2-right", appearance=2),
                    ],
                ),
                AgentRole(
                    role_id="planner",
                    label="Planner",
                    max_parallel_runs=2,
                    seats=[
                        AgentSeat(seat_id="office-upper-row-1-left", appearance=5),
                        AgentSeat(seat_id="office-upper-row-1-right", appearance=7),
                    ],
                ),
            ]
        )
        scheduler = SchedulerSettings(max_concurrent_tasks=3)

        review_ids = [
            task_repository.create_review_task(REPO_ID, pull_number, permission_mode="A")
            for pull_number in (21, 22)
        ]
        research_ids = [
            task_repository.create_command_task(
                role_id="researcher",
                routing_mode="direct",
                instruction=f"리서치 {index}",
                target_repo_id=0,
            )
            for index in range(2)
        ]
        planner_ids = [
            task_repository.create_command_task(
                role_id="planner",
                routing_mode="direct",
                instruction=f"기획 {index}",
                target_repo_id=0,
            )
            for index in range(2)
        ]
        all_task_ids = review_ids + research_ids + planner_ids

        stop = threading.Event()
        lock = threading.Lock()
        active_seats: dict[str, str] = {}
        duplicate_seat_detected = False
        max_global_active = 0
        done_count = 0

        def enter_active(task_id: str) -> None:
            nonlocal duplicate_seat_detected, max_global_active
            seat_id = self._read_seat_id(task_id)
            with lock:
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
                if done_count == len(all_task_ids):
                    stop.set()

        def fake_run_claimed_review(task, project_id, *, model_runner) -> str:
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
                    result_markdown="리뷰 완료",
                    error_code=None,
                )
            mark_finished()
            return "completed"

        def fake_complete_model_text(
            provider_id: str,
            model_id: str,
            messages,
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
            return "명령 완료"

        original_cmd_execute = command_runner.execute_claimed_command_task

        def tracked_cmd_execute(claimed: command_runner.ClaimedCommandExecution) -> tuple[str, str]:
            result = original_cmd_execute(claimed)
            mark_finished()
            return result

        with (
            patch.object(review_runner, "load_scheduler_settings", return_value=scheduler),
            patch.object(review_runner, "load_agent_settings", return_value=agents),
            patch.object(review_runner, "load_allowed_repositories", return_value={PROJECT_ID: self.repo}),
            patch.object(review_runner, "resolve_role_models", return_value=self.models),
            patch.object(review_runner, "_run_claimed_review_task", side_effect=fake_run_claimed_review),
            patch.object(command_runner, "load_scheduler_settings", return_value=scheduler),
            patch.object(command_runner, "load_agent_settings", return_value=agents),
            patch.object(command_runner, "resolve_role_models", return_value=self.models),
            patch.object(command_runner, "complete_model_text", side_effect=fake_complete_model_text),
        ):
            with ThreadPoolExecutor(max_workers=3) as worker_pool:
                futures = [
                    worker_pool.submit(
                        watch_parallel_tasks,
                        "review",
                        review_runner.claim_next_review_execution,
                        review_runner.execute_claimed_review_task,
                        poll_interval_seconds=0.02,
                        stop_event=stop,
                    ),
                    worker_pool.submit(
                        watch_parallel_tasks,
                        "command:researcher",
                        partial(command_runner.claim_next_command_execution, role_id="researcher"),
                        tracked_cmd_execute,
                        poll_interval_seconds=0.02,
                        stop_event=stop,
                    ),
                    worker_pool.submit(
                        watch_parallel_tasks,
                        "command:planner",
                        partial(command_runner.claim_next_command_execution, role_id="planner"),
                        tracked_cmd_execute,
                        poll_interval_seconds=0.02,
                        stop_event=stop,
                    ),
                ]
                exit_codes = [future.result(timeout=10.0) for future in futures]

        self.assertEqual(exit_codes, [0, 0, 0])
        self.assertFalse(duplicate_seat_detected)
        self.assertGreaterEqual(max_global_active, 2)
        self.assertLessEqual(max_global_active, 3)
        self.assertEqual(read_leased_office_seats(), [])
        with self.test_engine.connect() as connection:
            statuses = dict(connection.execute(text("SELECT task_id, status FROM tasks")).all())
        self.assertEqual(statuses, {task_id: "completed" for task_id in all_task_ids})


if __name__ == "__main__":
    unittest.main()
