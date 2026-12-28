"""두 합성 프로젝트의 접근·수집 권한·동시 checkout·봉인 스냅샷 회귀 검증"""

import json
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4
from zipfile import ZipFile, ZipInfo

import httpx2
import test_runtime_ui as runtime_ui

from app.infrastructure.github import github_checkout, github_client
from app.modules.orchestration import snapshot_qa_service
from app.modules.projects.projects_router import get_reviewable_repositories
from app.modules.projects.repository_settings import AllowedRepository
from app.modules.runtimes.contracts import RuntimeWorkspace
from app.modules.tasks import runtime_execution
from app.modules.workspaces import workspace_router, workspace_store
from app.modules.workspaces.checkout_archive import UnsafeCheckout
from app.modules.workspaces.workspace_store import WorkspaceConflict, WorkspaceOwner
from app.workers import unified_dispatch


SHA = "a" * 40
SECOND_SHA = "b" * 40
ACTION = {"X-Office-Action": "workspace-checkout"}


def archive(entries: dict[str | ZipInfo, str]) -> bytes:
    """네트워크를 사용하지 않는 저장소 ZIP fixture 구성"""
    buffer = BytesIO()
    with ZipFile(buffer, "w") as writer:
        for name, content in entries.items():
            writer.writestr(name, content)
    return buffer.getvalue()


class WorkspaceFlowTests(runtime_ui.RuntimeScreenFixture):
    """실제 HTTP 라우터와 임시 DB에서 작업 소유권 및 스냅샷 연결 검증"""

    def _configure_runtime_boundary(self, root: Path) -> None:
        """두 프로젝트와 실제 파일 저장소, 합성 저장소 응답을 테스트 앱에 연결"""
        super()._configure_runtime_boundary(root)
        self.root = root / "workspaces"
        self.enterContext(patch.object(workspace_store, "WORKSPACE_ROOT", self.root))
        self.first = runtime_ui.PROJECT.model_copy(update={"workspace_checkout": True})
        self.second = AllowedRepository(project_id="second", repo_id=8, installation_id=2, workspace_checkout=True)
        self.repositories = {self.first.project_id: self.first, self.second.project_id: self.second}
        self.settings.projects[self.first.project_id] = self.settings.projects[self.first.project_id].model_copy(
            update={"workspace": RuntimeWorkspace(workspace_id="first-approved", snapshot_sha=SHA)},
        )
        self.settings.projects[self.second.project_id] = self.settings.projects[self.first.project_id].model_copy(
            update={"workspace": RuntimeWorkspace(workspace_id="second-approved", snapshot_sha=SECOND_SHA)},
        )
        self.enterContext(patch.object(workspace_router, "load_runtime_profiles", self.rules))
        self.enterContext(patch.object(snapshot_qa_service, "load_runtime_profiles", self.rules))
        self.enterContext(patch.object(runtime_execution, "load_allowed_repositories", return_value=self.repositories))
        self.fetch = self.enterContext(patch.object(workspace_router, "fetch_checkout", side_effect=self._source))

    def _source(self, repository: AllowedRepository, sha: str) -> bytes:
        """저장소별 서로 다른 파일과 제외되어야 하는 인증 파일 반환"""
        self.assertEqual(sha, SHA if repository == self.first else SECOND_SHA)
        tree = f"{repository.project_id}-{sha[:7]}"
        return archive({
            f"{tree}/src/message.txt": repository.project_id, f"{tree}/.env.local": "excluded",
            f"{tree}/.git/config": "excluded", f"{tree}/secrets/token.txt": "excluded",
        })

    def _task(self, repository: AllowedRepository) -> str:
        """허용된 읽기 프로필로 작업 접수 및 승인된 base SHA 고정"""
        self.command_permissions.return_value = self.repositories
        return self._enqueue(project_id=repository.project_id, runtime={"mode": "automatic", "capability": "workspace_read"})

    def _url(self, repository: AllowedRepository, task: str) -> str:
        """프로젝트와 작업을 함께 요구하는 Workspace 경로 반환"""
        return f"/api/projects/{repository.project_id}/workspaces/{task}"

    def test_project_boundary_read_checkout_and_idempotent_snapshot(self) -> None:
        """두 작업의 내용을 격리하고 다른 프로젝트·비허용 접근·구독 실행을 차단"""
        first, second = self._task(self.first), self._task(self.second)
        first_url, second_url = self._url(self.first, first), self._url(self.second, second)
        with patch.object(runtime_ui.app, "dependency_overrides", {}):
            self.assertEqual(self.client.get(first_url).status_code, 401)
        runtime_ui.app.dependency_overrides[get_reviewable_repositories] = lambda: self.repositories
        self.assertEqual(self.client.post(first_url).status_code, 403)
        self.assertEqual(self.client.post(self._url(self.first, second), headers=ACTION).status_code, 404)
        self.fetch.assert_not_called()
        a = self.client.post(first_url, headers=ACTION)
        b = self.client.post(second_url, headers=ACTION)
        self.assertEqual(a.status_code, 200, a.text)
        self.assertEqual(b.status_code, 200, b.text)
        self.assertNotEqual(a.json()["content_sha256"], b.json()["content_sha256"])
        self.assertEqual(self.client.post(first_url, headers=ACTION).json(), a.json())
        self.assertEqual(self.client.get(first_url).json(), a.json())
        self.assertEqual(self.fetch.call_count, 2)
        runtime_ui.app.dependency_overrides[get_reviewable_repositories] = lambda: {self.first.project_id: self.first}
        self.assertEqual(self.client.get(second_url).status_code, 404)
        self.assertEqual(self.client.post(second_url, headers=ACTION).status_code, 404)
        self.assertEqual(self.fetch.call_count, 2)
        snapshot = workspace_store.WorkspaceSnapshot.model_validate(a.json())
        owner = WorkspaceOwner.model_validate(snapshot.model_dump(exclude={"content_sha256", "files", "created_at"}))
        with workspace_store.open_read_checkout(owner) as path:
            self.assertEqual((path / "src/message.txt").read_text(), self.first.project_id)
            self.assertEqual({item.name for item in path.iterdir()}, {"src"})
            self.assertFalse((path / "src/message.txt").stat().st_mode & 0o200)
            with self.assertRaises(WorkspaceConflict):
                with workspace_store.open_read_checkout(owner):
                    self.fail("checkout이 중복 점유되었습니다.")
        self.assertFalse(path.exists())
        remaining = {first, second}
        for _ in range(2):
            claimed = self.worker.claim_next()
            assert claimed is not None
            self.assertIn(claimed.task_id, remaining)
            remaining.remove(claimed.task_id)
            self.assertEqual(unified_dispatch.execute_claimed_unified_task(claimed), (claimed.task_id, "failed"))
        self.runner.execute.assert_not_called()

    def test_managed_qa_requires_verified_archive(self) -> None:
        """QA 승인용 관리 프로젝트에서 봉인 전·변조 후에 스냅샷 사용 금지"""
        self.command_permissions.return_value = self.repositories
        parent = self._enqueue(role_id="pm", routing_mode="orchestrated", project_id=self.first.project_id,
                               runtime=runtime_ui.AUTOMATIC_PLAN, snapshot_qa=True)
        with self.engine.connect() as connection:
            with self.assertRaises(snapshot_qa_service.QaWorkflowConflict):
                snapshot_qa_service._authorized_plan(connection, parent, self.repositories)
        owner = WorkspaceOwner(project_id=self.first.project_id, task_id=parent, repo_id=self.first.repo_id,
                               installation_id=self.first.installation_id, workspace_id="first-approved", base_sha=SHA)
        workspace_store.prepare_workspace_snapshot(owner, lambda: self._source(self.first, SHA))
        with self.engine.connect() as connection:
            snapshot_qa_service._authorized_plan(connection, parent, self.repositories)
        payload = self.root / owner.project_id / parent / "sealed" / "files.zip"
        payload.chmod(0o600)
        payload.write_bytes(b"changed")
        with self.engine.connect() as connection:
            with self.assertRaises(snapshot_qa_service.QaWorkflowConflict):
                snapshot_qa_service._authorized_plan(connection, parent, self.repositories)


class CheckoutIsolationTests(TestCase):
    """실제 파일시스템과 모의 GitHub 경계의 최소 권한 및 실패 복구 검증"""

    def setUp(self) -> None:
        """새 저장 경로와 합성 작업 소유권 구성"""
        self.root = Path(self.enterContext(TemporaryDirectory())) / "checkouts"
        self.enterContext(patch.object(workspace_store, "WORKSPACE_ROOT", self.root))
        self.owner = WorkspaceOwner(project_id="alpha", task_id=str(uuid4()), repo_id=1, installation_id=2,
                                    workspace_id="approved", base_sha=SHA)

    def test_path_rejection_cleanup_and_single_writer(self) -> None:
        """악성 경로·링크·별칭과 동시 생성 차단 뒤 같은 작업 재시도 허용"""
        link = ZipInfo("root/link")
        link.create_system = 3
        link.external_attr = 0o120777 << 16
        for entries in ({"root/../escape": "bad"}, {link: "outside"}, {"root/A/x": "a", "root/a/y": "b"}):
            with self.subTest(entries=entries), self.assertRaises(UnsafeCheckout):
                workspace_store.prepare_workspace_snapshot(self.owner, lambda: archive(entries))
        task = self.root / self.owner.project_id / self.owner.task_id
        self.assertEqual({path.name for path in task.iterdir()}, {".lock"})

        entered, release = Event(), Event()

        def fetch() -> bytes:
            """다른 쓰기 요청이 도착할 때까지 첫 수집을 보류"""
            entered.set()
            self.assertTrue(release.wait(3))
            return archive({"root/file.txt": "fixed"})

        with ThreadPoolExecutor() as workers:
            first = workers.submit(workspace_store.prepare_workspace_snapshot, self.owner, fetch)
            try:
                self.assertTrue(entered.wait(2))
                with self.assertRaises(WorkspaceConflict):
                    workspace_store.prepare_workspace_snapshot(self.owner, fetch)
            finally:
                release.set()
            self.assertEqual(first.result().files, 1)
        with self.assertRaises(WorkspaceConflict):
            workspace_store.prepare_workspace_snapshot(self.owner.model_copy(update={"base_sha": SECOND_SHA}), fetch)

    def test_same_tree_has_same_digest_independent_of_archive_order_and_date(self) -> None:
        """작업별 폴더가 달라도 동일한 파일의 봉인 체크섬은 일관되게 유지"""
        first = workspace_store.prepare_workspace_snapshot(
            self.owner, lambda: archive({"root/b.txt": "b", "root/a.txt": "a"}),
        )
        second = workspace_store.prepare_workspace_snapshot(
            self.owner.model_copy(update={"task_id": str(uuid4())}),
            lambda: archive({ZipInfo("root/a.txt"): "a", ZipInfo("root/b.txt"): "b"}),
        )
        self.assertEqual(first.content_sha256, second.content_sha256)

    def test_network_scope_and_download_exclude_review_write_and_token_forwarding(self) -> None:
        """설치 토큰의 단일 저장소·Contents 읽기 범위와 공식 다운로드 호스트 검증"""
        repo = AllowedRepository(project_id="alpha", repo_id=1, installation_id=2, workspace_checkout=True)
        payload = archive({"root/file.txt": "fixed"})
        location = f"https://codeload.github.com/org/alpha/legacy.zip/{SHA}?token=mock-download"
        permission = "read"
        scoped_repo = 1
        calls = []

        def api(request: httpx2.Request) -> httpx2.Response:
            """토큰 발급과 설치 리소스 교집합, 고정 SHA 아카이브 응답 모사"""
            path = request.url.path
            calls.append(path)
            if path.endswith("/access_tokens"):
                self.assertEqual(json.loads(request.content), {"repository_ids": [1], "permissions": {"contents": "read"}})
                return httpx2.Response(201, json={"token": "mock-installation", "permissions": {
                    "contents": permission, "metadata": "read",
                }})
            self.assertEqual(request.headers["Authorization"], "Bearer mock-installation")
            if path == "/installation/repositories":
                return httpx2.Response(200, json={"total_count": 1, "repositories": [{
                    "id": scoped_repo, "name": "alpha", "owner": {"login": "org"},
                }]})
            self.assertEqual(path, f"/repos/org/alpha/zipball/{SHA}")
            return httpx2.Response(302, headers={"Location": location})

        download = Mock()
        download.getresponse.return_value.status = 200
        download.getresponse.return_value.getheader.return_value = "identity"
        download.getresponse.return_value.read1.side_effect = (payload, b"")
        with (
            patch.object(github_client, "create_app_jwt", return_value="mock-app"),
            patch.object(github_checkout, "_github_client",
                         side_effect=lambda: httpx2.Client(base_url="https://api.github.com", transport=httpx2.MockTransport(api))),
            patch.object(github_checkout, "HTTPSConnection", return_value=download) as connect,
        ):
            self.assertEqual(github_checkout.fetch_checkout(repo, SHA), payload)
            connect.assert_called_once_with("codeload.github.com", timeout=10)
            download.request.assert_called_once_with(
                "GET", f"/org/alpha/legacy.zip/{SHA}?token=mock-download", headers={"Accept-Encoding": "identity"},
            )
            self.assertEqual(len(calls), 3)
            location = location.replace("org/alpha", "org/another")
            with self.assertRaises(github_checkout.CheckoutSourceError):
                github_checkout.fetch_checkout(repo, SHA)
            connect.assert_called_once()
            self.assertEqual(len(calls), 6)
            permission = "write"
            with self.assertRaises(github_checkout.CheckoutSourceError):
                github_checkout.fetch_checkout(repo, SHA)
            self.assertEqual(len(calls), 7)
            permission, scoped_repo = "read", 2
            with self.assertRaises(github_checkout.CheckoutSourceError):
                github_checkout.fetch_checkout(repo, SHA)
            self.assertEqual(len(calls), 9)
            connect.assert_called_once()
