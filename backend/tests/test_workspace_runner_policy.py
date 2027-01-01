"""승인 대기·저장소 범위·봉인 작업공간 Runner를 실제 워커와 함께 검증"""

import os
import sys
from importlib import import_module
from io import BytesIO
from pathlib import Path
from threading import Thread
from unittest.mock import patch
from zipfile import ZipFile

import test_runtime_ui as runtime_ui
from sqlalchemy import text

from app.modules.permissions import permission_repository
from app.modules.runtimes import runtime_profiles
from app.modules.runtimes.contracts import RuntimeWorkspace
from app.modules.tasks import runtime_execution
from app.modules.workspaces import workspace_store
from app.workers import unified_dispatch


TOKEN = "r" * 32
SHA = "a" * 40


class WorkspaceRunnerPolicyTests(runtime_ui.RuntimeScreenFixture):
    """임시 DB·파일시스템·루프백 HTTP로 작업 승인과 읽기 권한의 실행 경계 검증"""

    @classmethod
    def setUpClass(cls) -> None:
        """독립 Runner를 테스트에서만 동적 로딩"""
        with patch.object(sys, "path", [str(runtime_ui.BACKEND_DIR.parent / "agent-server"), *sys.path]):
            cls.workspace_server = import_module("workspace_server")

    def _configure_runtime_boundary(self, root: Path) -> None:
        """합성 프로젝트와 새 검증 프로필의 승인·임대 저장 연결"""
        super()._configure_runtime_boundary(root)
        self.repository = runtime_ui.PROJECT.model_copy(update={"workspace_checkout": True})
        self.root = root / "workspaces"
        self.enterContext(patch.object(permission_repository, "engine", self.engine))
        self.enterContext(patch.object(workspace_store, "WORKSPACE_ROOT", self.root))
        self.enterContext(patch.object(runtime_execution, "load_allowed_repositories", return_value={
            self.repository.project_id: self.repository,
        }))
        self.settings.profiles["workspace-check"] = runtime_profiles.RuntimeProfileDefinition(runtime="fixture")
        self.settings.projects[self.repository.project_id] = runtime_profiles.ProjectRuntimeRules(
            allowed_profiles=["workspace-check"],
            automatic={"workspace_read": "workspace-check"},
            workspace=RuntimeWorkspace(workspace_id="approved", snapshot_sha=SHA),
        )

    def setUp(self) -> None:
        """테스트 관리자에게 작업의 현재 설치·저장소 접근권 부여"""
        super().setUp()
        self.command_permissions.return_value = {self.repository.project_id: self.repository}

    def _queue(self, mode: str) -> str:
        """운영 API로 봉인 검증 명령을 등록하고 테스트 아카이브를 준비"""
        task = self._enqueue(
            project_id=self.repository.project_id, instruction="poc:workspace-read", permission_mode=mode,
            runtime={"mode": "manual", "capability": "workspace_read", "profile_id": "workspace-check"},
        )
        owner = workspace_store.WorkspaceOwner(
            project_id=self.repository.project_id, task_id=task, repo_id=self.repository.repo_id,
            installation_id=self.repository.installation_id, workspace_id="approved", base_sha=SHA,
        )
        source = BytesIO()
        with ZipFile(source, "w") as archive:
            archive.writestr("root/workspace.txt", f"approved sample {task}")
        workspace_store.prepare_workspace_snapshot(owner, source.getvalue)
        return task

    def _runner(self, task: str) -> "workspace_server.WorkspaceRunner":
        """Docker 격리 프로브와 별개로 실제 봉인본 검증기의 HTTP 경계 기동"""
        directory = self.root / self.repository.project_id / task / "sealed"
        server = self.workspace_server.WorkspaceRunner(("127.0.0.1", 0), TOKEN, directory)
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.enterContext(patch.dict(os.environ, {
            "AGENT_SERVER_WORKSPACE_PORT": str(server.server_port), "AGENT_SERVER_WORKSPACE_TOKEN": TOKEN,
        }))
        return server

    def _pending(self, task: str) -> dict:
        """대기 상태에서 좌석·임대·런타임 예약이 없는지 확인"""
        with self.engine.connect() as connection:
            row = connection.execute(text("""
                SELECT tasks.status, lease_token, lease_seat, run_id, request_id, tool_action
                FROM tasks
                JOIN permission_requests AS permission USING(task_id)
                LEFT JOIN runtime_runs USING(task_id)
                WHERE task_id = :task AND permission.status = 'pending'
            """), {"task": task}).mappings().one()
        self.assertEqual((row["status"], row["lease_token"], row["lease_seat"], row["run_id"]),
                         ("waiting_approval", None, None, None))
        self.assertEqual(row["tool_action"], "runner.workspace_read")
        return dict(row)

    def _decide(self, task: str, request: str, decision: str) -> int:
        """기존 관리자 권한 결정 API로 해당 요청 하나만 처리"""
        return self.client.patch(f"/api/tasks/{task}/permission-requests/{request}", json={"decision": decision},
                                 headers={"X-Office-Action": "task-permission-decision"}).status_code

    def test_approval_wait_releases_slot_and_expired_grant_never_dispatches(self) -> None:
        """A 대기 중 B 실행, 승인 만료 시 재요청, 30분 지연 뒤 재승인 사용 검증"""
        waiting = self._queue("A")
        self.assertIsNone(self.worker.claim_next())
        request = self._pending(waiting)["request_id"]
        other = self._queue("B")
        self._runner(other)
        self.assertEqual(self._run(other), (other, "completed"))

        self.command_permissions.return_value = {}
        self.assertEqual(self._decide(waiting, request, "approved"), 404)
        self.command_permissions.return_value = {self.repository.project_id: self.repository}
        self.assertEqual(self._decide(waiting, request, "approved"), 204)
        self.assertEqual(self._decide(waiting, request, "approved"), 409)
        with self.engine.begin() as connection:
            connection.execute(text("UPDATE task_grants SET expires_at = datetime('now', '-1 second')"))
        server = self._runner(waiting)
        self.assertIsNone(self.worker.claim_next())
        again = self._pending(waiting)["request_id"]
        self.assertNotEqual(request, again)
        self.assertFalse(server.used)
        self.assertEqual(self._decide(waiting, again, "approved"), 204)
        with self.engine.begin() as connection:
            duration = connection.execute(text("""
                SELECT unixepoch(expires_at) - unixepoch(granted_at)
                FROM task_grants WHERE request_id = :request_id
            """), {"request_id": again}).scalar_one()
            self.assertEqual(duration, 3600)
            # 워커가 승인 30분 후에 복귀하는 상황을 대기 없이 재현
            connection.execute(text("""
                UPDATE task_grants SET granted_at = datetime(granted_at, '-30 minutes'),
                    expires_at = datetime(expires_at, '-30 minutes') WHERE request_id = :request_id
            """), {"request_id": again})
        self.assertEqual(self._run(waiting), (waiting, "completed"))
        self.assertTrue(server.used)
        detail = self.client.get(f"/api/tasks/{waiting}").json()
        self.assertEqual(detail["result_markdown"], f"approved sample {waiting}")
        self.api_key.assert_not_called()

    def test_denial_and_c_mode_keep_mount_and_task_boundary(self) -> None:
        """거절 작업을 실행하지 않고 C 모드여도 다른 작업 마운트 접근 차단"""
        denied = self._queue("A")
        server = self._runner(denied)
        self.assertIsNone(self.worker.claim_next())
        self.assertEqual(self._decide(denied, self._pending(denied)["request_id"], "denied"), 204)
        self.assertEqual(self.client.get(f"/api/tasks/{denied}").json()["status"], "blocked")
        self.assertIsNone(self.worker.claim_next())
        self.assertFalse(server.used)

        wrong_mount = self._queue("C")
        self.assertEqual(self._run(wrong_mount), (wrong_mount, "failed"))
        self.assertEqual(self.client.get(f"/api/tasks/{wrong_mount}").json()["runtime"]["error_code"], "permission_denied")
        self.assertFalse(server.used)
        valid = self._queue("C")
        self._runner(valid)
        self.assertEqual(self._run(valid), (valid, "completed"))
        self.api_key.assert_not_called()

    def test_workspace_recovers_lost_http_response_without_reading_twice(self) -> None:
        """실제 루프백 연결의 응답을 끊고 같은 시도의 고정 파일 결과 복구"""
        task = self._queue("B")
        self._runner(task)
        handler = self.workspace_server.WorkspaceRequestHandler
        respond = handler._respond
        requests = []

        def drop_read_response(receiver, status, result: dict) -> None:
            """읽기 응답만 끊고 이후 상태 조회는 정상 처리"""
            requests.append(receiver.path)
            if receiver.path == self.workspace_server.RUN_PATH:
                receiver.close_connection = True
                return
            respond(receiver, status, result)

        with patch.object(handler, "_respond", drop_read_response):
            self.assertEqual(self._run(task), (task, "completed"))
        self.assertEqual(requests, [self.workspace_server.RUN_PATH, self.workspace_server.STATUS_PATH])
        self.assertEqual(self.client.get(f"/api/tasks/{task}").json()["result_markdown"], f"approved sample {task}")
