"""읽기 전용 Agent Server 결과의 단건 워커·작업 상세·SSE 통합 회귀 검사"""

import asyncio
import io
import os
import sys
import tempfile
import unittest
from contextlib import aclosing, redirect_stdout
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from threading import Thread
from unittest.mock import patch
from uuid import UUID

from alembic import command
from alembic.config import Config
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text

from app.core import database
from app.modules.agents.agent_settings import AgentRole, AgentSeat, AgentSettings
from app.modules.auth.github_auth import require_github_session
from app.modules.office import office_router
from app.modules.runtimes.fixture_client import FixtureRunnerClient
from app.modules.runtimes.runtime_repository import get_runtime_run, list_runtime_events
from app.modules.scheduling.scheduler_settings import SchedulerSettings
from app.modules.tasks import fixture_execution, task_repository
from app.modules.tasks.command_repository import FIXTURE_COMMAND_INSTRUCTION
from app.modules.tasks.tasks_router import tasks_router
from app.workers import unified_worker
from app.workers.task_leases import TaskLeaseLostError


BACKEND_DIR = Path(__file__).resolve().parents[1]
AGENT_SERVER_DIR = BACKEND_DIR.parent / "agent-server"
TOKEN = "a" * 32


class FixtureWorkerTests(unittest.TestCase):
    """임시 DB와 실제 루프백 Agent Server로 승인된 단건 경로 검증"""

    @classmethod
    def setUpClass(cls) -> None:
        """현행 마이그레이션으로 독립 SQLite 파일과 샘플 서버 준비"""
        directory = cls.enterClassContext(tempfile.TemporaryDirectory())
        db_url = f"sqlite:///{(Path(directory) / 'worker.sqlite3').as_posix()}"
        configuration = Config(str(BACKEND_DIR / "alembic.ini"))
        configuration.set_main_option("sqlalchemy.url", db_url)
        command.upgrade(configuration, "head")
        cls.engine = create_engine(db_url, connect_args={"autocommit": False})
        cls.addClassCleanup(cls.engine.dispose)
        event.listen(cls.engine, "connect", database.enable_foreign_keys)

        spec = spec_from_file_location("fixture_http_server", AGENT_SERVER_DIR / "server.py")
        assert spec is not None and spec.loader is not None
        module = module_from_spec(spec)
        spec.loader.exec_module(module)
        fixture = AGENT_SERVER_DIR / "fixtures" / "workspace.txt"
        cls.fixture_text = fixture.read_text(encoding="utf-8").strip()
        server = module.FixtureRunner(("127.0.0.1", 0), TOKEN, fixture)
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        worker.start()
        cls.addClassCleanup(server.server_close)
        cls.addClassCleanup(worker.join)
        cls.addClassCleanup(server.shutdown)
        cls.runner_port = server.server_port

    def setUp(self) -> None:
        """워커와 조회를 테스트 DB에 연결하고 Developer 테스트 좌석 배정"""
        for module in (database, task_repository, fixture_execution):
            self.enterContext(patch.object(module, "engine", self.engine))
        agents = AgentSettings(roles=[AgentRole(
            role_id="developer",
            label="Developer",
            max_parallel_runs=1,
            seats=[AgentSeat(seat_id="office-lower-row-1-left", appearance=0)],
        )])
        self.enterContext(patch.object(fixture_execution, "load_agent_settings", return_value=agents))
        self.enterContext(patch.object(fixture_execution, "load_scheduler_settings", return_value=SchedulerSettings()))
        self.runner = FixtureRunnerClient(token=TOKEN, port=self.runner_port)

    def _queue(self, instruction: str = FIXTURE_COMMAND_INSTRUCTION, target_repo_id: int | None = None) -> UUID:
        """기존 명령 큐 등록 경로를 사용해 초기 상태 이력이 있는 대기 작업 생성"""
        return UUID(task_repository.create_command_task(
            role_id="developer", routing_mode="direct", instruction=instruction, target_repo_id=target_repo_id,
        ))

    def _read_detail(self, task_id: UUID) -> dict[str, object]:
        """인증된 작업 상세 라우트의 응답을 테스트 DB에서 조회"""
        app = FastAPI()
        app.include_router(tasks_router)
        app.dependency_overrides[require_github_session] = lambda: None
        with TestClient(app) as client:
            response = client.get(f"/api/tasks/{task_id}")
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_cli_routes_only_selected_task_and_surfaces_detail_and_sse(self) -> None:
        """지정 UUID의 샘플 결과만 작업 상세와 기존 SSE 상태 이력에 반영"""
        other_task = self._queue()
        task_id = self._queue()
        _, cursor, _ = task_repository.read_task_snapshot()
        argv = ["unified_worker", "--fixture-task-id", str(task_id), "--fixture-runner-port", str(self.runner_port)]
        with (
            patch.object(sys, "argv", argv),
            patch.dict(os.environ, {"AGENT_SERVER_POC_TOKEN": TOKEN}),
            patch.object(unified_worker, "_validate_startup_configuration", side_effect=AssertionError("API startup")),
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(unified_worker.main(), 0)
        self.assertEqual(output.getvalue().strip(), f"{task_id} completed")
        detail = self._read_detail(task_id)
        self.assertEqual(detail["task_id"], str(task_id))
        self.assertEqual(detail["status"], "completed")
        self.assertEqual(detail["result_markdown"], self.fixture_text)
        self.assertEqual(self._read_detail(other_task)["status"], "queued")
        self.assertIsNone(fixture_execution.run_fixture_command_task(task_id, self.runner))
        with self.engine.connect() as connection:
            run_id = connection.execute(text("SELECT run_id FROM runtime_runs WHERE task_id = :task_id"),
                                        {"task_id": str(task_id)}).scalar_one()
            run = get_runtime_run(connection, run_id)
            assert run is not None
            self.assertEqual((run.status, run.profile_id, run.last_seq), ("completed", "fixture-read", 3))
            self.assertEqual([entry.kind for entry in list_runtime_events(connection, run_id)],
                             ["reserved", "started", "completed"])

        async def collect_sse() -> list[tuple[str | None, object]]:
            """기존 재연결 커서 뒤의 상태 변경 2건만 수신 후 스트림 닫기"""
            with patch.object(office_router, "require_github_session", return_value=None):
                async with aclosing(office_router.stream_task_events(Request({"type": "http"}), cursor)) as stream:
                    messages = [await anext(stream), await anext(stream)]
            return [(message.event, message.data) for message in messages]

        self.assertEqual(asyncio.run(asyncio.wait_for(collect_sse(), timeout=3)), [
            ("task_status_changed", {"task_id": str(task_id), "previous_status": "queued", "status": "running"}),
            ("task_status_changed", {"task_id": str(task_id), "previous_status": "running", "status": "completed"}),
        ])

    def test_rejects_normal_and_project_tasks_for_fixture_mode(self) -> None:
        """일반 지시 또는 저장소가 지정된 작업의 강제 전환 금지"""
        with patch.object(FixtureRunnerClient, "read_fixture", side_effect=AssertionError("unexpected runner call")):
            for task_id in (self._queue("일반 작업"), self._queue(target_repo_id=17)):
                self.assertIsNone(fixture_execution.run_fixture_command_task(task_id, self.runner))
                self.assertEqual(self._read_detail(task_id)["status"], "queued")

    def test_runner_auth_failure_is_persisted_without_fallback(self) -> None:
        """내부 인증 실패가 기존 작업의 실패 상태와 오류 코드로 반영됨을 확인"""
        task_id = self._queue()
        unauthorized = FixtureRunnerClient(token="b" * 32, port=self.runner_port)
        self.assertEqual(fixture_execution.run_fixture_command_task(task_id, unauthorized), (str(task_id), "failed"))
        detail = self._read_detail(task_id)
        self.assertEqual(detail["error_code"], "authentication")
        self.assertIsNone(detail["result_markdown"])

    def test_task_save_failure_rolls_back_terminal_runtime_event(self) -> None:
        """작업 결과 저장 예외에서 같은 트랜잭션의 런타임 종료 이벤트도 롤백"""
        task_id = self._queue()
        with (
            patch.object(fixture_execution, "persist_command_outcome", side_effect=RuntimeError("저장 실패")),
            self.assertRaisesRegex(RuntimeError, "저장 실패"),
        ):
            fixture_execution.run_fixture_command_task(task_id, self.runner)

        with self.engine.begin() as connection:
            run_id = connection.execute(text("SELECT run_id FROM runtime_runs WHERE task_id = :task_id"),
                                        {"task_id": str(task_id)}).scalar_one()
            run = get_runtime_run(connection, run_id)
            assert run is not None
            self.assertEqual((run.status, run.last_seq), ("running", 2))
            self.assertEqual([item.kind for item in list_runtime_events(connection, run_id)], ["reserved", "started"])
            connection.execute(text("UPDATE tasks SET lease_expires_at = 0 WHERE task_id = :task_id"),
                               {"task_id": str(task_id)})

    def test_stale_response_cannot_overwrite_replaced_lease(self) -> None:
        """Runner 응답 전 임대가 교체되면 이전 응답과 완료 상태를 저장하지 않음"""
        task_id = self._queue()

        def replace_lease() -> str:
            """외부 호출 중 다른 워커가 작업 임대를 인계받은 상태 재현"""
            with self.engine.begin() as connection:
                connection.execute(
                    text("UPDATE tasks SET lease_token = 'replacement' WHERE task_id = :task_id"),
                    {"task_id": str(task_id)},
                )
            return "stale fixture result"

        with (
            patch.object(FixtureRunnerClient, "read_fixture", side_effect=replace_lease),
            self.assertRaises(TaskLeaseLostError),
        ):
            fixture_execution.run_fixture_command_task(task_id, self.runner)
        detail = self._read_detail(task_id)
        self.assertEqual(detail["status"], "running")
        self.assertIsNone(detail["result_markdown"])
        with self.engine.begin() as connection:
            self.assertEqual(connection.execute(text("SELECT status FROM runtime_runs WHERE task_id = :task_id"),
                                                {"task_id": str(task_id)}).scalar_one(), "running")
            connection.execute(text("UPDATE tasks SET lease_expires_at = 0 WHERE task_id = :task_id"),
                               {"task_id": str(task_id)})
