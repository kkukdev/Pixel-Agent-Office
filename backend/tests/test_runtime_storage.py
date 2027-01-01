"""런타임 프로필 YAML 호환성과 추가 스키마의 시도·Lease·이벤트 저장 회귀 검사"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from alembic import command
from alembic.config import Config
from pydantic import ValidationError
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Connection

from app.core.database import enable_foreign_keys
from app.modules.providers import provider_settings
from app.modules.runtimes import runtime_profiles
from app.modules.runtimes.contracts import (
    RuntimeAttempt, RuntimeEvent, RuntimeProfile, RuntimeRequest, RuntimeSelection, RuntimeWorkspace,
)
from app.modules.runtimes.runtime_repository import (
    append_runtime_event, get_runtime_run, list_runtime_events, reserve_runtime_attempt,
)
from app.modules.tasks.command_repository import claim_next_command_task
from app.modules.tasks.task_repository import insert_command_task
from app.workers.task_leases import TaskLeaseLostError


BACKEND_DIR = Path(__file__).resolve().parents[1]


class RuntimeProfileTests(unittest.TestCase):
    """기존 공급자 YAML을 기본 API 프로필로 재사용하고 독립 CLI 정의 검증"""

    def setUp(self) -> None:
        """실제 저장소 설정 대신 임시 역할별 모델 및 런타임 YAML 선택"""
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.providers = self.directory / "providers.yaml"
        self.profiles = self.directory / "runtime-profiles.yaml"
        self.enterContext(patch.object(provider_settings, "PROVIDER_SETTINGS_PATH", self.providers))
        self.enterContext(patch.object(runtime_profiles, "RUNTIME_PROFILES_PATH", self.profiles))

    def test_legacy_primary_fallback_tokens_and_override_are_preserved(self) -> None:
        """프로필 파일 없이 기존 API 모델과 설정되지 않은 역할 기본값을 그대로 조회"""
        before = "roles:\n  developer:\n    primary: {provider: nvidia, model_id: legacy/model, max_tokens: 1024}\n"
        before += "    fallback: {provider: openai, model_id: fallback-model}\n"
        self.providers.write_text(before, encoding="utf-8")

        selected = runtime_profiles.resolve_runtime_profile("developer")
        self.assertIsInstance(selected, runtime_profiles.ApiRuntimeProfile)
        self.assertEqual(selected.profile_id, "existing-api")
        self.assertEqual(selected.capability, "text")
        self.assertEqual(selected.models, provider_settings.resolve_role_models("developer", None))
        self.assertEqual(selected.models.primary.max_tokens, 1024)
        self.assertEqual(selected.models.fallback.model_id, "fallback-model")
        self.assertEqual(runtime_profiles.resolve_runtime_profile("qa").models, provider_settings.DEFAULT_ROLE_MODELS)
        self.assertEqual(runtime_profiles.resolve_runtime_profile("developer", model_override="other/model").models.primary.model_id,
                         "other/model")
        self.assertEqual(self.providers.read_text(encoding="utf-8"), before)

    def test_explicit_cli_profile_and_invalid_definitions(self) -> None:
        """CLI 프로필은 읽기 전용이며 인증정보·예약 이름과 같은 부적합 선언 차단"""
        self.profiles.write_text("profiles:\n  codex-read: {runtime: codex_cli}\n", encoding="utf-8")
        selected = runtime_profiles.resolve_runtime_profile("developer", profile_id="codex-read")
        self.assertEqual((selected.runtime, selected.capability), ("codex_cli", "workspace_read"))
        with self.assertRaises(runtime_profiles.RuntimeProfileError):
            runtime_profiles.resolve_runtime_profile("developer", profile_id="unknown")
        with self.assertRaises(runtime_profiles.RuntimeProfileError):
            runtime_profiles.resolve_runtime_profile("developer", profile_id="codex-read", model_override="other/model")

        for definitions in (
            "  existing-api: {runtime: codex_cli}",
            "  codex-read: {runtime: codex_cli, api_key: unsupported}",
            "  reserved-test: {runtime: fixture}",
        ):
            with self.subTest(definitions=definitions):
                self.profiles.write_text(f"profiles:\n{definitions}\n", encoding="utf-8")
                with self.assertRaises(runtime_profiles.RuntimeProfileError):
                    runtime_profiles.load_runtime_profiles()
                self.assertEqual(runtime_profiles.resolve_runtime_profile("developer").runtime, "api")

    def test_selection_and_read_only_workspace_constraints(self) -> None:
        """수동 선택의 명시 프로필과 CLI 실행의 스냅샷·권한 조합 검증"""
        with self.assertRaises(ValidationError):
            RuntimeSelection(mode="manual")
        with self.assertRaises(ValidationError):
            RuntimeSelection(mode="automatic", profile_id="codex-read")

        attempt = RuntimeAttempt(task_id="00000000-0000-0000-0000-000000000001",
                                 run_id="00000000-0000-0000-0000-000000000002",
                                 attempt_id="00000000-0000-0000-0000-000000000003")
        read = RuntimeProfile(profile_id="codex-read", runtime="codex_cli")
        with self.assertRaises(ValidationError):
            RuntimeRequest(attempt=attempt, profile=read, instruction="샘플", deadline=120, permission_profile="read-only")
        workspace = RuntimeWorkspace(workspace_id="poctest", snapshot_sha="0" * 64)
        request = RuntimeRequest(attempt=attempt, profile=read, instruction="샘플", deadline=120,
                                 permission_profile="read-only", workspace=workspace)
        self.assertNotIn("lease_token", request.model_dump())


class RuntimeStorageTests(unittest.TestCase):
    """임시 SQLite에서 마이그레이션과 기존 작업·런타임 상태의 독립성 확인"""

    def setUp(self) -> None:
        """기존 0020까지 적용된 임시 DB에 대기 API 작업과 이력 생성"""
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        url = f"sqlite:///{(directory / 'runtime.sqlite3').as_posix()}"
        self.config = Config(str(BACKEND_DIR / "alembic.ini"))
        self.config.set_main_option("sqlalchemy.url", url)
        command.upgrade(self.config, "0020")
        self.engine = create_engine(url, connect_args={"autocommit": False})
        self.addCleanup(self.engine.dispose)
        event.listen(self.engine, "connect", enable_foreign_keys)
        with self.engine.begin() as connection:
            self.task_id = insert_command_task(
                connection, role_id="developer", routing_mode="direct", instruction="기존 텍스트 작업",
                target_repo_id=None, permission_mode="B",
            )
        self.profile = RuntimeProfile(profile_id="codex-read", runtime="codex_cli")
        self.selection = RuntimeSelection(mode="manual", profile_id=self.profile.profile_id)

    def _claim(self, connection: Connection) -> str:
        """기존 명령 점유로 작업의 실제 Lease 발급"""
        task = claim_next_command_task(connection, role_id="developer", model="runner:codex-read",
                                       max_concurrent_tasks=1, max_role_parallel_runs=1, max_model_parallel_runs=1)
        assert task is not None and task.task_id == self.task_id
        return task.lease_token

    def test_migration_round_trip_preserves_existing_rows_and_history(self) -> None:
        """0020 DB와 스키마가 업그레이드 및 빈 실행 테이블 다운그레이드 후에도 동일"""
        with self.engine.connect() as connection:
            before_tasks = connection.execute(text("SELECT * FROM tasks")).all()
            before_history = connection.execute(text("SELECT * FROM task_status_history")).all()
            inspector = inspect(connection)
            before_tables = set(inspector.get_table_names())
            before_task_schema = connection.execute(text("SELECT sql FROM sqlite_master WHERE name = 'tasks'")).scalar_one()

        command.upgrade(self.config, "0021")
        self.assertEqual(set(inspect(self.engine).get_table_names()) - before_tables, {"runtime_runs", "runtime_events"})
        command.downgrade(self.config, "0020")
        with self.engine.connect() as connection:
            self.assertEqual(set(inspect(connection).get_table_names()), before_tables)
            self.assertEqual(connection.execute(text("SELECT sql FROM sqlite_master WHERE name = 'tasks'")).scalar_one(),
                             before_task_schema)
            self.assertEqual(connection.execute(text("SELECT * FROM tasks")).all(), before_tasks)
            self.assertEqual(connection.execute(text("SELECT * FROM task_status_history")).all(), before_history)

    def test_artifact_migration_preserves_existing_workspace_and_preview_rows(self) -> None:
        """0025 작업과 Preview 이력을 보존하고 데이터가 있는 0026 철회를 차단"""
        command.upgrade(self.config, "0025")
        with self.engine.begin() as connection:
            connection.execute(text("""
                INSERT INTO preview_runs (run_id, task_id, project_id, approval_json, status, created_at, expires_at)
                VALUES ('fixture-run', :task, 'fixture', '{}', 'stopped', 1, 2)
            """), {"task": self.task_id})
            baseline = connection.execute(text("SELECT * FROM tasks")).all()
            preview_baseline = connection.execute(text("SELECT * FROM preview_runs")).all()
            pre_upgrade_tables = set(inspect(connection).get_table_names())
        command.upgrade(self.config, "0026")
        self.assertEqual(set(inspect(self.engine).get_table_names()) - pre_upgrade_tables, {"workspace_artifacts"})
        with self.engine.begin() as connection:
            self.assertEqual(connection.execute(text("SELECT * FROM tasks")).all(), baseline)
            self.assertEqual(connection.execute(text("SELECT * FROM preview_runs")).all(), preview_baseline)
            connection.execute(text("""
                INSERT INTO workspace_artifacts (artifact_id, project_id, task_id, source_key, source_json, sha256,
                                                 size_bytes, created_at, expires_at)
                VALUES ('fixture-artifact', 'fixture', :task, 'key', '{}', 'sha', 0, 1, 2)
            """), {"task": self.task_id})
        with self.assertRaisesRegex(RuntimeError, "산출물 이력"):
            command.downgrade(self.config, "0025")
        with self.engine.begin() as connection:
            connection.execute(text("DELETE FROM workspace_artifacts"))
        command.downgrade(self.config, "0025")
        with self.engine.connect() as connection:
            self.assertEqual(set(inspect(connection).get_table_names()), pre_upgrade_tables)
            self.assertEqual(connection.execute(text("SELECT * FROM preview_runs")).all(), preview_baseline)

    def test_preview_console_migration_preserves_legacy_preview_status(self) -> None:
        """기존 Preview 상태 한 건만 복원하고 신규 전이 이력을 보호"""
        command.upgrade(self.config, "0026")
        with self.engine.begin() as connection:
            connection.execute(text("""
                INSERT INTO preview_runs (run_id, task_id, project_id, approval_json, status, created_at, expires_at)
                VALUES ('fixture-run', :task, 'fixture', '{}', 'expired', 1, 2)
            """), {"task": self.task_id})
            baseline = connection.execute(text("SELECT * FROM preview_runs")).all()
        command.upgrade(self.config, "0027")
        with self.engine.begin() as connection:
            self.assertEqual(connection.execute(text("SELECT * FROM preview_runs")).all(), baseline)
            self.assertEqual(connection.execute(text("""
                SELECT run_id, status, diagnostic FROM preview_console_events
            """)).all(), [("fixture-run", "expired", None)])
            connection.execute(text("""
                INSERT INTO preview_console_events (run_id, status, observed_at)
                VALUES ('fixture-run', 'stopped', 3)
            """))
        with self.assertRaisesRegex(RuntimeError, "콘솔 전이 이력"):
            command.downgrade(self.config, "0026")

    def test_reservation_replays_by_sequence_and_blocks_stale_attempts(self) -> None:
        """동일 임대 예약 멱등, 재생 커서, 새 임대의 시도 추가와 이전 응답 거절 검증"""
        command.upgrade(self.config, "head")
        with self.engine.begin() as connection:
            old_token = self._claim(connection)
            args = dict(task_id=self.task_id, profile=self.profile, selection=self.selection)
            first = reserve_runtime_attempt(connection, lease_token=old_token, **args)
            duplicate = reserve_runtime_attempt(connection, lease_token=old_token, **args)
            self.assertTrue(first.created)
            self.assertFalse(duplicate.created)
            self.assertEqual(first.run, duplicate.run)
            run_id, attempt_id = first.run.run_id, first.run.attempt_id
            started = RuntimeEvent(run_id=run_id, attempt_id=attempt_id, seq=2, kind="started")
            gap = RuntimeEvent(run_id=run_id, attempt_id=attempt_id, seq=4, kind="progress")
            self.assertTrue(append_runtime_event(connection, started, lease_token=old_token))
            self.assertFalse(append_runtime_event(connection, started, lease_token=old_token))
            self.assertFalse(append_runtime_event(connection, gap, lease_token=old_token))
            connection.execute(text("UPDATE tasks SET lease_expires_at = unixepoch() - 1 WHERE task_id = :task_id"),
                               {"task_id": self.task_id})
            expired = RuntimeEvent(run_id=run_id, attempt_id=attempt_id, seq=3, kind="progress")
            self.assertFalse(append_runtime_event(connection, expired, lease_token=old_token))
            connection.execute(text("""
                UPDATE tasks SET lease_token = 'replacement', lease_expires_at = unixepoch() + 60
                WHERE task_id = :task_id
            """),
                               {"task_id": self.task_id})
            with self.assertRaises(TaskLeaseLostError):
                reserve_runtime_attempt(connection, lease_token=old_token, **args)
            replacement = reserve_runtime_attempt(connection, lease_token="replacement", **args).run
            self.assertEqual(replacement.run_id, run_id)
            self.assertEqual(replacement.attempt_number, 2)
            self.assertNotEqual(replacement.attempt_id, attempt_id)
            self.assertFalse(append_runtime_event(connection, gap, lease_token="replacement"))
            failed = RuntimeEvent(run_id=run_id, attempt_id=replacement.attempt_id, seq=4, kind="failed",
                                  error_code="authentication")
            self.assertTrue(append_runtime_event(connection, failed, lease_token="replacement"))
            late = RuntimeEvent(run_id=run_id, attempt_id=replacement.attempt_id, seq=5, kind="started")
            self.assertFalse(append_runtime_event(connection, late, lease_token="replacement"))

        with self.engine.connect() as connection:
            run = get_runtime_run(connection, run_id)
            assert run is not None
            self.assertEqual((run.status, run.last_seq, run.error_code), ("failed", 4, "authentication"))
            replay = list_runtime_events(connection, run_id, after_seq=1, limit=3)
            self.assertEqual([event.seq for event in replay], [2, 3, 4])
            self.assertEqual([event.kind for event in replay], ["started", "reserved", "failed"])
            self.assertEqual([event.attempt_id for event in replay], [attempt_id, replacement.attempt_id, replacement.attempt_id])
            self.assertNotIn(old_token, str(run.model_dump()))
            self.assertNotEqual(connection.execute(text("SELECT lease_binding FROM runtime_runs")).scalar_one(), "replacement")
            self.assertEqual(connection.execute(text("SELECT count(*) FROM task_status_history")).scalar_one(), 2)

        with self.assertRaisesRegex(RuntimeError, "런타임 실행 이력"):
            command.downgrade(self.config, "0020")
