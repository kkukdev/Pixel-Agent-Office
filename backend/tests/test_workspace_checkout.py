"""두 합성 프로젝트의 접근·수집 권한·동시 checkout·봉인 스냅샷 회귀 검증"""

import json
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from os import environ, link, stat_result
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import time
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4
from zipfile import ZipFile, ZipInfo

import httpx2
import jwt
import test_runtime_ui as runtime_ui
from cryptography.hazmat.primitives.asymmetric import rsa

from app.infrastructure.github import github_checkout, github_client
from app.modules.artifacts import artifact_store, artifacts_router, maintenance
from app.modules.auth import access_auth
from app.modules.orchestration import snapshot_qa_service
from app.modules.previews import console_events, console_router, entry, lifecycle, manager_router
from app.modules.projects.projects_router import get_reviewable_repositories
from app.modules.projects.repository_settings import AllowedRepository
from app.modules.runtimes.contracts import RuntimeWorkspace
from app.modules.tasks import runtime_execution
from app.modules.workspaces import workspace_access, workspace_read, workspace_router, workspace_store
from app.modules.workspaces.checkout_archive import UnsafeCheckout
from app.modules.workspaces.workspace_store import WorkspaceConflict, WorkspaceOwner
from app.workers import unified_dispatch


SHA = "a" * 40
SECOND_SHA = "b" * 40
ACTION = {"X-Office-Action": "workspace-checkout"}


def archive(entries: dict[str | ZipInfo, str | bytes]) -> bytes:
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
        self.enterContext(patch.object(workspace_access, "load_runtime_profiles", self.rules))
        self.enterContext(patch.object(artifacts_router, "load_runtime_profiles", self.rules))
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
        self.assertEqual(self.client.get(f"/api/tasks/{first}").json()["workspace_project_id"], self.first.project_id)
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
        self.assertEqual(self.client.get(f"/api/tasks/{parent}").json()["workspace_project_id"], self.first.project_id)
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

    def _seal_fixture(self, repository: AllowedRepository, entries: dict[str, str | bytes]) -> tuple[str, dict]:
        """실제 checkout API에 테스트 아카이브를 게시하고 조회 참조 반환"""
        self.fetch.side_effect = None
        self.fetch.return_value = archive({f"root/{name}": content for name, content in entries.items()})
        runtime_ui.app.dependency_overrides[get_reviewable_repositories] = lambda: self.repositories
        url = self._url(repository, self._task(repository))
        response = self.client.post(url, headers=ACTION)
        self.assertEqual(response.status_code, 200, response.text)
        return url, response.json()

    def test_read_api_filters_paths_and_returns_exact_pinned_text(self) -> None:
        """트리와 텍스트가 같은 체크섬에서 읽히며 호스트 경로·바이너리·비밀 파일 차단"""
        data = {"src/main.txt": "한글\r\n", "src/empty.txt": "", "a.txt": "root", "data.bin": b"a\x00b",
                "bad.txt": b"\xff", "large.txt": "a" * (workspace_read.MAX_TEXT_BYTES + 1),
                ".env": "excluded", "config/providers.env": "private", ".codex/auth.json": "private"}
        url, snapshot = self._seal_fixture(self.first, data)
        query = {"content_sha256": snapshot["content_sha256"]}
        self.assertEqual(self.client.get(f"{url}/snapshots").json(), [snapshot])
        root = self.client.get(f"{url}/tree", params=query)
        self.assertEqual(root.status_code, 200, root.text)
        self.assertEqual(root.headers["cache-control"], "no-store")
        self.assertEqual(root.json()["snapshot"], snapshot)
        self.assertEqual([entry["path"] for entry in root.json()["entries"]], ["src", "a.txt", "bad.txt", "data.bin", "large.txt"])
        tree = self.client.get(f"{url}/tree", params={**query, "path": "src"}).json()
        self.assertEqual([entry["path"] for entry in tree["entries"]], ["src/empty.txt", "src/main.txt"])
        file = self.client.get(f"{url}/file", params={**query, "path": "src/main.txt"})
        self.assertEqual(file.json(), {"snapshot": snapshot, "path": "src/main.txt", "content": "한글\r\n", "size_bytes": 8})
        self.assertEqual(file.headers["cache-control"], "no-store")
        self.assertEqual(self.client.get(f"{url}/file", params={**query, "path": "src/empty.txt"}).json()["content"], "")
        for path, code in (("../a.txt", 422), ("/a.txt", 422), ("src\\main.txt", 422), ("C:/a.txt", 422),
                           ("src/main.txt/", 422), (".env", 404), (".codex/auth.json", 404), ("config/providers.env", 404),
                           ("data.bin", 415), ("bad.txt", 415), ("large.txt", 413), ("src", 404)):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(f"{url}/file", params={**query, "path": path}).status_code, code)
        self.assertEqual(self.client.get(f"{url}/tree", params={"content_sha256": "d" * 64}).status_code, 409)
        self.assertEqual(self.client.get(f"{url}/tree", params={"content_sha256": "not-a-checksum"}).status_code, 422)
        self.assertEqual(self.client.get(f"{url}/tree").status_code, 422)
        self.assertEqual(self.client.post(f"{url}/file", params={**query, "path": "a.txt"}).status_code, 405)
        self.fetch.assert_called_once()
        self.assertEqual({path.name for path in (self.root / self.first.project_id / snapshot["task_id"]).iterdir()}, {"sealed", ".lock"})

    def test_diff_requires_both_approved_snapshots_and_exact_checksums(self) -> None:
        """허용된 이전 커밋의 추가·삭제·수정과 줄바꿈을 실제 봉인본으로 비교"""
        base_url, base = self._seal_fixture(self.first, {"main.txt": "old", "removed.txt": "removed\n", "same.txt": "same"})
        previous = self.settings.projects[self.first.project_id]
        rules = previous.model_copy(update={"workspace": previous.workspace.model_copy(update={"snapshot_sha": SECOND_SHA})})
        self.settings.projects[self.first.project_id] = rules
        url, head = self._seal_fixture(self.first, {"main.txt": "new\n", "added.txt": "", "same.txt": "same",
                                                   "long.txt": "line\n" * (workspace_read.MAX_DIFF_LINES + 1)})
        params = {"content_sha256": head["content_sha256"], "base_task_id": base["task_id"],
                  "base_content_sha256": base["content_sha256"], "path": "main.txt"}
        self.assertEqual(self.client.get(f"{base_url}/snapshots").status_code, 409)
        self.assertEqual(self.client.get(f"{url}/diff", params=params).status_code, 409)
        rules.workspace_read_history.append(SHA)
        self.assertEqual(self.client.get(f"{base_url}/snapshots").json(), [base])
        self.assertEqual(self.client.get(base_url).status_code, 409)
        result = self.client.get(f"{url}/diff", params=params)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual((result.json()["snapshot"], result.json()["base_snapshot"]), (head, base))
        self.assertEqual(result.json()["patch"], "--- a/main.txt\n+++ b/main.txt\n@@ -1 +1 @@\n-old\n\\ No newline at end of file\n+new\n")
        for path, kind in (("same.txt", "unchanged"), ("removed.txt", "deleted"), ("added.txt", "added")):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(f"{url}/diff", params={**params, "path": path}).json()["change"], kind)
        self.assertEqual(self.client.get(f"{url}/diff", params={**params, "base_content_sha256": "e" * 64}).status_code, 409)
        self.assertEqual(self.client.get(f"{url}/diff", params={**params, "path": "long.txt"}).status_code, 413)
        rules.workspace_read_history.clear()
        self.assertEqual(self.client.get(f"{url}/diff", params=params).status_code, 409)

    def _artifact_diff_fixture(self) -> tuple[str, str, dict[str, str]]:
        """승인된 이전 커밋을 비교하는 두 합성 봉인본과 요청 구성"""
        base_url, base = self._seal_fixture(self.first, {"main.txt": "old\n", ".env": "fixture"})
        previous = self.settings.projects[self.first.project_id]
        self.settings.projects[self.first.project_id] = previous.model_copy(update={
            "workspace": previous.workspace.model_copy(update={"snapshot_sha": SECOND_SHA}), "workspace_read_history": [SHA],
        })
        url, head = self._seal_fixture(self.first, {"main.txt": "한글\n", "added.txt": "added", ".env": "fixture"})
        return f"{url}/artifacts", f"{base_url}/artifacts", {
            "content_sha256": head["content_sha256"], "base_task_id": base["task_id"],
            "base_content_sha256": base["content_sha256"], "path": "main.txt",
        }

    def test_artifact_diff_download_rechecks_both_snapshots_and_file_integrity(self) -> None:
        """동시 발행 멱등, 인증·소유권 회수, 경로·용량·파일 변조 거절"""
        url, base_url, request = self._artifact_diff_fixture()
        self.assertEqual(self.client.post(f"{url}/diff", json=request).status_code, 403)
        headers = {"X-Office-Action": "artifact-export-diff"}
        for path, code in (("../main.txt", 422), (".env", 404)):
            self.assertEqual(self.client.post(f"{url}/diff", json={**request, "path": path}, headers=headers).status_code, code)
        self.assertEqual(self.client.post(f"{url}/diff", json={**request, "base_content_sha256": "e" * 64}, headers=headers).status_code, 409)
        with patch.object(artifact_store, "MAX_FILE_BYTES", 1):
            self.assertEqual(self.client.post(f"{url}/diff", json=request, headers=headers).status_code, 413)
        with ThreadPoolExecutor(max_workers=2) as executor:
            requests = [executor.submit(self.client.post, f"{url}/diff", json=request, headers=headers) for _ in range(2)]
            first, retry = (future.result() for future in requests)
        self.assertEqual(first.status_code, 200, first.text)
        meta = first.json()
        self.assertEqual(retry.json(), meta)
        self.assertEqual(meta["source"]["base_snapshot"]["content_sha256"], request["base_content_sha256"])
        self.assertEqual(meta["source"]["snapshot"]["content_sha256"], request["content_sha256"])
        self.assertEqual(meta["source"]["path"], request["path"])
        artifact_id = meta["artifact_id"]
        self.assertEqual(self.client.get(url).json(), [meta])
        self.assertEqual(self.client.get(f"{url}/{artifact_id}").json(), meta)
        download_url = f"{url}/{artifact_id}/download"
        download = self.client.get(download_url)
        self.assertEqual(download.status_code, 200, download.text)
        self.assertEqual((sha256(download.content).hexdigest(), len(download.content)), (meta["sha256"], meta["size_bytes"]))
        self.assertEqual(download.headers["content-digest"], f"sha-256=:{b64encode(sha256(download.content).digest()).decode()}:")
        self.assertEqual(download.headers["content-disposition"], 'attachment; filename="workspace.diff"')
        self.assertEqual(download.headers["cache-control"], "private, no-store")
        self.assertEqual(download.headers["x-content-type-options"], "nosniff")
        self.assertIn("+한글\n".encode(), download.content)
        with patch.object(runtime_ui.app, "dependency_overrides", {}):
            self.assertEqual(self.client.get(download_url).status_code, 401)
        self.assertEqual(self.client.get(f"{base_url}/{artifact_id}/download").status_code, 404)
        self.assertEqual(self.client.get(download_url.replace(f"/{self.first.project_id}/", f"/{self.second.project_id}/")).status_code, 404)

        self.settings.projects[self.first.project_id].workspace_read_history.clear()
        self.assertEqual(self.client.get(download_url).status_code, 404)
        self.assertEqual(self.client.get(url).json(), [])
        self.settings.projects[self.first.project_id].workspace_read_history.append(SHA)
        blob = artifact_store._directory() / f"{artifact_id}.blob"
        blob.write_bytes(b"x" * len(download.content))
        self.assertEqual(self.client.get(download_url).status_code, 409)
        outside = self.root / "external"
        outside.write_bytes(download.content)
        blob.unlink()
        try:
            link(outside, blob)
        except PermissionError as error:
            if getattr(error, "winerror", None) not in (5, 1314):
                raise
            blob.write_bytes(download.content)
            original_lstat = Path.lstat

            def linked_file(path: Path) -> stat_result:
                """Windows 제한 환경에서 실제 파일의 링크 수 검사만 모의"""
                info = original_lstat(path)
                if path != blob:
                    return info
                values = list(info)
                values[3] = 2
                return stat_result(values)

            with patch.object(Path, "lstat", linked_file):
                self.assertEqual(self.client.get(download_url).status_code, 409)
            blob.unlink()
        else:
            self.assertEqual(self.client.get(download_url).status_code, 409)
        self.assertEqual(self.client.post(f"{url}/diff", json=request, headers=headers).json(), meta)
        self.assertEqual(self.client.get(download_url).content, outside.read_bytes())
        for limit, value in (("MAX_PER_TASK", 1), ("MAX_ARTIFACTS", 1), ("MAX_STORE_BYTES", meta["size_bytes"])):
            with self.subTest(limit=limit), patch.object(artifact_store, limit, value):
                self.assertEqual(self.client.post(f"{url}/diff", json={**request, "path": "added.txt"}, headers=headers).status_code, 409)

    def test_artifact_expiry_and_cleanup_recover_interrupted_publish(self) -> None:
        """DB 확정 전 중단·파일 정리 실패를 재시도하고 만료 직후 다운로드 거절"""
        url, _, request = self._artifact_diff_fixture()
        headers = {"X-Office-Action": "artifact-export-diff"}
        original = artifact_store._write_blob

        def interrupted(directory: Path, artifact_id: str, data: bytes) -> None:
            """정상 파일 교체 뒤 DB 커밋 이전의 장애 재현"""
            original(directory, artifact_id, data)
            raise OSError("fixture")

        with patch.object(artifact_store, "_write_blob", side_effect=interrupted):
            self.assertEqual(self.client.post(f"{url}/diff", json=request, headers=headers).status_code, 503)
        self.assertEqual(self.client.get(url).json(), [])
        directory = artifact_store._directory()
        leftovers = list(directory.glob("*.blob"))
        self.assertEqual(len(leftovers), 1)
        pending = directory / f"{uuid4()}.pending"
        pending.write_bytes(b"partial")
        unrelated = directory / "operator-notes.txt"
        unrelated.write_text("preserve", encoding="utf-8")
        cleanup = artifact_store.purge_expired()
        self.assertEqual((cleanup.expired, cleanup.orphaned, cleanup.failed), (0, 2, 0))
        self.assertTrue(unrelated.is_file())
        meta = self.client.post(f"{url}/diff", json=request, headers=headers).json()
        artifact_id = meta["artifact_id"]
        blob = directory / f"{artifact_id}.blob"
        download_url = f"{url}/{artifact_id}/download"
        self.assertEqual(meta["expires_at"] - meta["created_at"], artifact_store.RETENTION_SECONDS)
        with patch.object(artifact_store, "time", return_value=meta["expires_at"]):
            self.assertEqual(self.client.get(download_url).status_code, 404)
            self.assertTrue(blob.exists())
            with patch.object(Path, "unlink", side_effect=PermissionError):
                self.assertEqual(artifact_store.purge_expired().failed, 1)
            self.assertTrue(blob.exists())
            maintenance.ArtifactMaintenance().sweep_if_due()
            self.assertFalse(blob.exists())
            self.assertEqual(self.client.get(download_url).status_code, 404)
            self.assertEqual(artifact_store.purge_expired().expired, 0)
            regenerated = self.client.post(f"{url}/diff", json=request, headers=headers).json()
            self.assertNotEqual(regenerated["artifact_id"], artifact_id)

    def test_artifact_preview_report_uses_settled_metadata_only(self) -> None:
        """같은 봉인본 실행의 정규화 상태 리포트만 발행·다운로드"""
        url, snapshot = self._seal_fixture(self.first, {"index.html": "<p>report</p>"})
        image_id = "sha256:" + "c" * 64
        self.repositories[self.first.project_id] = self.first.model_copy(update={"preview_builder_image_id": image_id})
        host = {"Authorization": "Bearer " + "p" * 32}
        body = {"content_sha256": snapshot["content_sha256"]}
        report = f"{url}/artifacts/preview-report"
        headers = {"X-Office-Action": "artifact-export-preview-report"}
        with patch.dict(environ, {"PREVIEW_MANAGER_TOKEN": "p" * 32}):
            run = self.client.post(f"{url}/preview/runs", json={**body, "profile": "vite-static-v1"},
                                   headers={"X-Office-Action": "preview-start"}).json()
            request = {**body, "run_id": run["run_id"]}
            self.assertEqual(self.client.post(report, headers=headers, json=request).status_code, 409)
            self.client.post("/api/internal/preview/claim", headers=host)
            proof = {**request, "builder_image_id": image_id}
            for outcome in ("build_failed", "removed"):
                self.assertEqual(self.client.post("/api/internal/preview/report", headers=host,
                                                  json={**proof, "outcome": outcome}).status_code, 200)
            self.assertEqual(self.client.post(report, headers=headers, json={**request, "content_sha256": "a" * 64}).status_code, 409)
            exported = self.client.post(report, headers=headers, json=request)
            self.assertEqual(exported.status_code, 200, exported.text)
            meta = exported.json()
            payload = self.client.get(f"{url}/artifacts/{meta['artifact_id']}/download").json()
            self.assertEqual(meta["source"]["status"], "build_failed")
            self.assertEqual((payload["status"], payload["run_id"]), ("build_failed", run["run_id"]))
            self.assertNotIn("approval", payload)
            self.assertEqual(self.client.post(report, headers=headers, json=request).json(), meta)

    def test_preview_console_resumes_batched_diagnostics_and_rejects_raw_text(self) -> None:
        """동일 실행 SSE 승인·배치 제한·이전 커서 재생과 원문 차단 검증"""
        url, snapshot = self._seal_fixture(self.first, {"index.html": "<p>console</p>"})
        image = "sha256:" + "c" * 64
        self.repositories[self.first.project_id] = self.first.model_copy(update={"preview_builder_image_id": image})
        host = {"Authorization": "Bearer " + "p" * 32}
        query = {"content_sha256": snapshot["content_sha256"]}

        def read_frames(response: httpx2.Response) -> list[dict]:
            """브라우저가 받는 SSE의 타입·커서·JSON 묶음 확인"""
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.headers["x-accel-buffering"], "no")
            frames = []
            for record in response.text.split("\n\n"):
                if not record:
                    continue
                self.assertIn("event: preview_console_batch", record)
                fields = dict(line.split(": ", 1) for line in record.splitlines())
                frame = json.loads(fields["data"])
                self.assertEqual(int(fields["id"]), frame["events"][-1]["seq"])
                frames.append(frame)
            return frames

        with (patch.dict(environ, {"PREVIEW_MANAGER_TOKEN": "p" * 32}),
              patch.object(console_router, "WINDOW_SECONDS", 0)):
            run = self.client.post(f"{url}/preview/runs", json={**query, "profile": "vite-static-v1"},
                                   headers={"X-Office-Action": "preview-start"}).json()
            endpoint = f"{url}/preview/runs/{run['run_id']}/console"
            first = read_frames(self.client.get(endpoint, params=query))[0]
            self.assertEqual((first["build"], first["http"], first["events"][0]["status"]), ("pending", "not_run", "queued"))
            cursor = first["events"][-1]["seq"]
            with patch.object(runtime_ui.app, "dependency_overrides", {}):
                self.assertEqual(self.client.get(endpoint, params=query).status_code, 401)
            self.assertEqual(self.client.get(endpoint, params={"content_sha256": "2" * 64}).status_code, 404)
            self.assertEqual(self.client.get(endpoint, params=query, headers={"Last-Event-ID": "invalid"}).status_code, 422)
            runtime_ui.app.dependency_overrides[get_reviewable_repositories] = lambda: {}
            self.assertEqual(self.client.get(endpoint, params=query).status_code, 404)
            runtime_ui.app.dependency_overrides[get_reviewable_repositories] = lambda: self.repositories
            self.client.post("/api/internal/preview/claim", headers=host)
            proof = {**query, "run_id": run["run_id"], "builder_image_id": image}
            self.assertEqual(self.client.post("/api/internal/preview/report", headers=host,
                json={**proof, "outcome": "build_failed", "diagnostic": "fixture-secret/" + "x" * 5000}).status_code, 422)
            self.assertEqual(self.client.post("/api/internal/preview/report", headers=host,
                json={**proof, "outcome": "build_failed", "diagnostic": "vite"}).status_code, 200)
            self.assertEqual(self.client.post("/api/internal/preview/report", headers=host,
                json={**proof, "outcome": "removed"}).status_code, 200)
            replay = self.client.get(endpoint, params=query, headers={"Last-Event-ID": str(cursor)})
            self.assertNotIn("fixture-secret", replay.text)
            frame = read_frames(replay)[0]
            self.assertEqual((frame["build"], frame["http"]), ("failed", "not_run"))
            self.assertEqual([(item["status"], item["diagnostic"]) for item in frame["events"]],
                             [("building", None), ("stopping", "vite"), ("build_failed", None)])
            cursor = frame["events"][-1]["seq"]
            self.assertEqual(read_frames(self.client.get(endpoint, params=query, headers={"Last-Event-ID": str(cursor)})), [])
            with self.engine.begin() as connection:
                for _ in range(console_events.BATCH_SIZE + 2):
                    console_events.append_event(connection, run["run_id"], "build_failed", 1)
            large = read_frames(self.client.get(endpoint, params=query, headers={"Last-Event-ID": str(cursor)}))[0]
            self.assertEqual(len(large["events"]), console_events.BATCH_SIZE)
            tail = read_frames(self.client.get(endpoint, params=query, headers={"Last-Event-ID": str(large["events"][-1]["seq"])}))[0]
            self.assertEqual(len(tail["events"]), 2)
            self.assertGreater(tail["events"][0]["seq"], large["events"][-1]["seq"])
            another = self.client.post(f"{url}/preview/runs", json={**query, "profile": "vite-static-v1"},
                                       headers={"X-Office-Action": "preview-start"}).json()
            self.client.post("/api/internal/preview/claim", headers=host)
            proof["run_id"] = another["run_id"]
            steps = ({"outcome": "built", "output_sha256": "e" * 64},
                     {"outcome": "health_failed", "diagnostic": "http_timeout"}, {"outcome": "removed"})
            for step in steps:
                self.assertEqual(self.client.post("/api/internal/preview/report", headers=host, json={**proof, **step}).status_code, 200)
            health = read_frames(self.client.get(endpoint.replace(run["run_id"], another["run_id"]), params=query))[0]
            self.assertEqual((health["build"], health["http"]), ("passed", "failed"))
            self.assertEqual([item["diagnostic"] for item in health["events"] if item["diagnostic"]], ["http_timeout"])

    def test_read_api_rechecks_access_and_rejects_archive_links(self) -> None:
        """실제 엔드포인트의 인증·프로젝트 격리와 링크 포함 봉인본 거절"""
        url, first = self._seal_fixture(self.first, {"a.txt": "allowed"})
        _, other = self._seal_fixture(self.second, {"a.txt": "other"})
        query = {"content_sha256": first["content_sha256"], "path": "a.txt"}
        with patch.object(runtime_ui.app, "dependency_overrides", {}):
            self.assertEqual(self.client.get(f"{url}/file", params=query).status_code, 401)
        self.assertEqual(self.client.get(f"{url}/diff", params={**query, "base_task_id": other["task_id"],
                         "base_content_sha256": other["content_sha256"]}).status_code, 404)
        runtime_ui.app.dependency_overrides[get_reviewable_repositories] = lambda: {self.second.project_id: self.second}
        self.assertEqual(self.client.get(f"{url}/file", params=query).status_code, 404)
        runtime_ui.app.dependency_overrides[get_reviewable_repositories] = lambda: self.repositories
        sealed = self.root / self.first.project_id / first["task_id"] / "sealed"
        link = ZipInfo("a.txt")
        link.create_system = 3
        link.external_attr = 0o120777 << 16
        modified = archive({link: "outside"})
        (sealed / "files.zip").chmod(0o600)
        (sealed / "files.zip").write_bytes(modified)
        self.assertEqual(self.client.get(f"{url}/file", params=query).status_code, 409)
        forged_sha = sha256(modified).hexdigest()
        manifest = sealed / "manifest.json"
        manifest.chmod(0o600)
        manifest.write_text(json.dumps({**first, "content_sha256": forged_sha}), encoding="utf-8")
        self.assertEqual(self.client.get(f"{url}/tree", params={"content_sha256": forged_sha}).status_code, 409)

    def test_read_rejects_host_archive_symlink(self) -> None:
        """내용 체크섬이 그대로여도 봉인 ZIP의 호스트 심볼릭 링크 차단"""
        url, snapshot = self._seal_fixture(self.first, {"a.txt": "allowed"})
        archive_path = self.root / self.first.project_id / snapshot["task_id"] / "sealed" / "files.zip"
        target = self.root / "other.zip"
        target.write_bytes(archive_path.read_bytes())
        link_path = archive_path.with_name("link.zip")
        try:
            link_path.symlink_to(target)
        except OSError as error:
            if getattr(error, "winerror", None) != 1314:
                raise
            self.skipTest("현재 Windows 세션에 심볼릭 링크 생성 권한이 없습니다.")
        archive_path.chmod(0o600)
        link_path.replace(archive_path)
        self.assertEqual(self.client.get(f"{url}/file", params={
            "content_sha256": snapshot["content_sha256"], "path": "a.txt",
        }).status_code, 409)

    def test_read_openapi_describes_selectors_and_limits(self) -> None:
        """읽기 엔드포인트가 체크섬·비교 참조와 정규화된 오류 계약을 선언"""
        route = "/api/projects/{project_id}/workspaces/{task_id}"
        paths = self.client.get("/openapi.json").json()["paths"]
        for suffix in ("/snapshots", "/tree", "/file", "/diff"):
            self.assertEqual(set(paths[route + suffix]), {"get"})
        diff = paths[route + "/diff"]["get"]
        fields = {param["name"] for param in diff["parameters"] if param["in"] == "query" and param["required"]}
        self.assertEqual(fields, {"content_sha256", "base_task_id", "base_content_sha256", "path"})
        self.assertTrue({"200", "401", "404", "409", "413", "415", "422"} <= diff["responses"].keys())

    def test_snapshot_events_wait_for_publication_and_resume_by_digest(self) -> None:
        """봉인 전 구독의 게시 알림과 재연결 커서 중복 방지 검증"""
        task = self._task(self.first)
        url = self._url(self.first, task)
        runtime_ui.app.dependency_overrides[get_reviewable_repositories] = lambda: self.repositories
        waiting = Event()
        read_manifest = workspace_store.read_workspace_manifest

        def observe(owner: WorkspaceOwner) -> workspace_store.WorkspaceSnapshot:
            """아직 게시되지 않은 상태를 읽은 시점에만 테스트 작성자 시작"""
            try:
                return read_manifest(owner)
            except FileNotFoundError:
                waiting.set()
                raise

        with (
            patch.object(workspace_router, "require_github_session", side_effect=lambda _: self._session()),
            patch.object(workspace_router, "get_reviewable_repositories", return_value=self.repositories) as authorized,
            patch.object(workspace_router, "read_workspace_manifest", side_effect=observe),
            patch.object(workspace_router, "EVENT_POLL_SECONDS", 0.02),
            patch.object(workspace_router, "EVENT_WINDOW_SECONDS", 1.0),
            ThreadPoolExecutor() as workers,
        ):
            stream = workers.submit(self.client.get, f"{url}/events")
            self.assertTrue(waiting.wait(2))
            posted = self.client.post(url, headers=ACTION).json()
            initial = stream.result(timeout=3)
            authorized.assert_called_once()
            self.assertEqual(initial.status_code, 200, initial.text)
            self.assertIn("no-store", initial.headers["cache-control"].split(", "))
            self.assertEqual(initial.text.count("event: workspace_snapshot_changed"), 1)
            self.assertIn(f"id: {posted['content_sha256']}", initial.text)
            payload = next(row.removeprefix("data: ") for row in initial.text.splitlines() if row.startswith("data: "))
            self.assertEqual(json.loads(payload), {key: posted[key] for key in ("project_id", "task_id", "base_sha", "content_sha256")})
            resumed = self.client.get(f"{url}/events", headers={"Last-Event-ID": posted["content_sha256"]})
            self.assertNotIn("workspace_snapshot_changed", resumed.text)
            missed = self.client.get(f"{url}/events", headers={"Last-Event-ID": "f" * 64})
            self.assertEqual(missed.text.count("workspace_snapshot_changed"), 1)
            self.assertEqual(self.client.get(f"{url}/events", headers={"Last-Event-ID": "123"}).status_code, 422)

            # 연결 이후 저장소 권한을 잃으면 새 봉인본이 생겨도 알림 미전송
            waiting.clear()
            revoked = self._url(self.first, self._task(self.first))
            authorized.return_value = {}
            refused = workers.submit(self.client.get, f"{revoked}/events")
            self.assertTrue(waiting.wait(2))
            self.assertEqual(self.client.post(revoked, headers=ACTION).status_code, 200)
            self.assertNotIn("workspace_snapshot_changed", refused.result(timeout=3).text)
        with patch.object(runtime_ui.app, "dependency_overrides", {}):
            self.assertEqual(self.client.get(f"{url}/events").status_code, 401)
        runtime_ui.app.dependency_overrides[get_reviewable_repositories] = lambda: {}
        self.assertEqual(self.client.get(f"{url}/events").status_code, 404)

    def test_download_is_bound_to_readable_snapshot_and_file_limits(self) -> None:
        """다운로드의 원본 바이트·안전 헤더 및 동일 스냅샷 승인 검사"""
        content = "한글\r\n"
        url, snapshot = self._seal_fixture(self.first, {"src/한글.txt": content, "bin.txt": b"\0", "config/keys.env": "excluded",
                                                       "large.txt": "x" * (workspace_read.MAX_TEXT_BYTES + 1)})
        query = {"content_sha256": snapshot["content_sha256"], "path": "src/한글.txt"}
        response = self.client.get(f"{url}/download", params=query)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.content, content.encode("utf-8"))
        self.assertEqual(response.headers["content-type"], "application/octet-stream")
        self.assertEqual(response.headers["content-disposition"], "attachment; filename=workspace-file.txt; filename*=UTF-8''%ED%95%9C%EA%B8%80.txt")
        self.assertEqual((response.headers["cache-control"], response.headers["x-content-type-options"]), ("no-store", "nosniff"))
        for path, status in (("bin.txt", 415), ("config/keys.env", 404), ("large.txt", 413), ("../exit.txt", 422)):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(f"{url}/download", params={**query, "path": path}).status_code, status)
        wrong = self.client.get(f"{url}/download", params={**query, "content_sha256": "f" * 64})
        self.assertEqual(wrong.status_code, 409)
        self.assertNotIn("content-disposition", wrong.headers)
        runtime_ui.app.dependency_overrides[get_reviewable_repositories] = lambda: {self.second.project_id: self.second}
        self.assertEqual(self.client.get(f"{url}/download", params=query).status_code, 404)

    def test_preview_approval_requires_current_snapshot_and_project_builder(self) -> None:
        """관리자 승인과 프로젝트의 이미지 ID 및 현재 봉인 체크섬 일치 확인"""
        url, snapshot = self._seal_fixture(self.first, {"index.html": "<p>fixture</p>"})
        endpoint = f"{url}/preview/approval"
        body = {"profile": "vite-static-v1", "content_sha256": snapshot["content_sha256"]}
        headers = {"X-Office-Action": "preview-build-approve"}
        self.assertEqual(self.client.post(endpoint, json=body).status_code, 403)
        self.assertEqual(self.client.post(endpoint, json=body, headers=headers).status_code, 404)
        image_id = "sha256:" + "c" * 64
        self.repositories[self.first.project_id] = self.first.model_copy(update={"preview_builder_image_id": image_id})
        with patch.object(runtime_ui.app, "dependency_overrides", {}):
            self.assertEqual(self.client.post(endpoint, json=body, headers=headers).status_code, 401)
        self.assertEqual(self.client.post(endpoint, json={**body, "profile": "custom"}, headers=headers).status_code, 422)
        self.assertEqual(self.client.post(endpoint, json={**body, "content_sha256": "b" * 64}, headers=headers).status_code, 409)
        accepted = self.client.post(endpoint, json=body, headers=headers)
        self.assertEqual(accepted.status_code, 200, accepted.text)
        self.assertEqual(accepted.json()["builder_image_id"], image_id)
        self.assertEqual(accepted.json()["task_id"], snapshot["task_id"])
        self.assertEqual(accepted.json()["content_sha256"], snapshot["content_sha256"])
        self.assertEqual(accepted.headers["cache-control"], "no-store")
        prior = self.settings.projects[self.first.project_id]
        self.settings.projects[self.first.project_id] = prior.model_copy(update={
            "workspace": prior.workspace.model_copy(update={"snapshot_sha": SECOND_SHA}), "workspace_read_history": [SHA],
        })
        self.assertEqual(self.client.get(f"{url}/snapshots").status_code, 200)
        self.assertEqual(self.client.post(endpoint, json=body, headers=headers).status_code, 409)

    def test_preview_lifecycle_recovers_and_rebuilds_on_same_snapshot(self) -> None:
        """실제 관리 API로 중복 시작·재빌드·정리 확인과 단계별 실패 검증"""
        url, snapshot = self._seal_fixture(self.first, {"index.html": "<p>preview</p>"})
        endpoint = f"{url}/preview/runs"
        image_id = "sha256:" + "c" * 64
        self.repositories[self.first.project_id] = self.first.model_copy(update={"preview_builder_image_id": image_id})
        body = {"profile": "vite-static-v1", "content_sha256": snapshot["content_sha256"]}
        host = {"Authorization": "Bearer " + "p" * 32}
        with patch.dict(environ, {"PREVIEW_MANAGER_TOKEN": "p" * 32}):
            self.assertEqual(self.client.post("/api/internal/preview/claim").status_code, 401)
            queued = self.client.post(endpoint, json=body, headers={"X-Office-Action": "preview-start"})
            self.assertEqual(queued.status_code, 200, queued.text)
            run = queued.json()
            self.assertEqual(self.client.post(endpoint, json=body, headers={"X-Office-Action": "preview-start"}).json(), run)
            claim = self.client.post("/api/internal/preview/claim", headers=host).json()
            self.assertEqual(claim["run"]["status"], "building")
            self.assertEqual(self.client.post("/api/internal/preview/claim", headers=host).json(), claim)
            proof = {"run_id": run["run_id"], "content_sha256": snapshot["content_sha256"], "builder_image_id": image_id}

            def report(outcome: str, **changes):
                """모의 호스트가 상태와 이미지·스냅샷 증거를 제출"""
                return self.client.post("/api/internal/preview/report", headers=host, json={**proof, "outcome": outcome, **changes})

            self.assertEqual(report("built", builder_image_id="sha256:" + "d" * 64, output_sha256="a" * 64).status_code, 409)
            checked = report("built", output_sha256="a" * 64).json()
            self.assertEqual(checked["status"], "checking")
            self.assertIsNone(checked["ready_at"])
            self.assertEqual(report("healthy", output_sha256="b" * 64).status_code, 409)
            self.assertEqual(report("healthy", output_sha256="a" * 64).json()["status"], "ready")
            rebuild = self.client.post(endpoint, params={"previous_run_id": run["run_id"]}, json=body,
                                       headers={"X-Office-Action": "preview-rebuild"}).json()
            self.assertEqual((rebuild["status"], rebuild["previous_run_id"]), ("queued", run["run_id"]))
            self.assertEqual(self.client.post(endpoint, params={"previous_run_id": run["run_id"]}, json=body,
                                              headers={"X-Office-Action": "preview-rebuild"}).json(), rebuild)
            self.assertEqual(self.client.post("/api/internal/preview/claim", headers=host).json()["run"]["status"], "stopping")
            self.assertEqual(report("removed").json()["status"], "stopped")
            self.assertEqual(self.client.post("/api/internal/preview/claim", headers=host).json()["run"]["run_id"], rebuild["run_id"])
            proof["run_id"] = rebuild["run_id"]
            self.assertEqual(report("built", output_sha256="c" * 64).json()["status"], "checking")
            self.assertEqual(report("health_failed").json()["status"], "stopping")
            self.assertEqual(report("removed").json()["status"], "health_failed")
            failed = self.client.get(endpoint).json()
            self.assertEqual((failed["status"], failed["output_sha256"], failed["ready_at"]), ("health_failed", "c" * 64, None))
            retry = self.client.post(endpoint, json=body, headers={"X-Office-Action": "preview-start"}).json()
            self.client.post("/api/internal/preview/claim", headers=host)
            proof["run_id"] = retry["run_id"]
            self.assertEqual(report("build_failed").json()["status"], "stopping")
            failed = report("removed").json()
            self.assertEqual((failed["status"], failed["built_at"], failed["output_sha256"]), ("build_failed", None, None))

    def test_preview_expiry_reserves_slot_until_cleanup_and_stop_is_idempotent(self) -> None:
        """TTL 도래 뒤 컨테이너 정리를 확인하기 전까지 다른 실행을 차단"""
        original, snapshot = self._seal_fixture(self.first, {"index.html": "<p>one</p>"})
        second, other = self._seal_fixture(self.first, {"index.html": "<p>two</p>"})
        image_id = "sha256:" + "c" * 64
        self.repositories[self.first.project_id] = self.first.model_copy(update={"preview_builder_image_id": image_id})
        host = {"Authorization": "Bearer " + "p" * 32}
        with patch.dict(environ, {"PREVIEW_MANAGER_TOKEN": "p" * 32}):
            def start(url, content):
                """같은 프로젝트의 별도 작업을 관리 경로로 등록"""
                return self.client.post(f"{url}/preview/runs", headers={"X-Office-Action": "preview-start"},
                                        json={"profile": "vite-static-v1", "content_sha256": content["content_sha256"]})

            with ThreadPoolExecutor(max_workers=2) as executor:
                first = executor.submit(start, original, snapshot)
                duplicate = executor.submit(start, original, snapshot)
                one = first.result().json()
                self.assertEqual(duplicate.result().json(), one)
            self.client.post("/api/internal/preview/claim", headers=host)
            self.assertEqual(start(second, other).status_code, 409)
            with patch.object(lifecycle, "time", return_value=one["expires_at"]):
                pending = self.client.post("/api/internal/preview/claim", headers=host).json()["run"]
                self.assertEqual(pending["status"], "stopping")
                self.assertEqual(start(second, other).status_code, 409)
                stop = self.client.post(f"{original}/preview/runs/{one['run_id']}/stop", headers={"X-Office-Action": "preview-stop"})
                self.assertEqual(stop.json()["status"], "stopping")
                payload = {key: one[key] for key in ("run_id", "content_sha256", "builder_image_id")}
                for _ in range(2):
                    removed = self.client.post("/api/internal/preview/report", headers=host, json={**payload, "outcome": "removed"})
                    self.assertEqual(removed.json()["status"], "expired")
            two = start(second, other).json()
            stop = self.client.post(f"{second}/preview/runs/{two['run_id']}/stop", headers={"X-Office-Action": "preview-stop"})
            self.assertEqual(stop.json()["status"], "stopped")

    def test_preview_entry_requires_separate_access_and_current_ready_snapshot(self) -> None:
        """별도 Access AUD·관리자·호스트와 같은 현재 준비 실행만 허용"""
        url, snapshot = self._seal_fixture(self.first, {"index.html": "<p>entry</p>"})
        image = "sha256:" + "c" * 64
        self.repositories[self.first.project_id] = self.first.model_copy(update={"preview_builder_image_id": image})
        access = "/api/internal/preview/access"
        origin = "preview-fixture.example.net"
        token = "p" * 32
        host_auth = {"Authorization": f"Bearer {token}"}
        environment = {
            "GITHUB_AUTH_REDIRECT_URI": "https://office.example.org/api/auth/github/callback",
            "CF_ACCESS_TEAM_DOMAIN": "fixture.cloudflareaccess.com", "CF_ACCESS_ADMIN_EMAIL": "admin@example.org",
            "CF_ACCESS_AUDIENCE": "office-audience", "PREVIEW_ACCESS_AUDIENCE": "preview-audience",
            "PREVIEW_BASE_DOMAIN": origin, "PREVIEW_MANAGER_TOKEN": token,
        }
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

        def signed(**overrides: str | int) -> dict[str, str]:
            """외부 통신 없이 실제 JWT 라이브러리로 합성 사용자 토큰 발급"""
            now = int(time())
            claims = {"aud": "preview-audience", "iss": "https://fixture.cloudflareaccess.com", "email": "admin@example.org",
                      "type": "app", "exp": now + 60, "iat": now, "nbf": now}
            value = jwt.encode({**claims, **overrides}, key, algorithm="RS256", headers={"kid": "fixture"})
            return {**host_auth, "Cf-Access-Jwt-Assertion": value}

        query = {"content_sha256": snapshot["content_sha256"]}
        with (patch.dict(environ, environment), patch.object(entry, "load_runtime_profiles", self.rules),
              patch.object(manager_router, "load_allowed_repositories", return_value=self.repositories),
              patch.object(access_auth, "_jwks_client") as jwks):
            jwks.return_value.get_signing_key.return_value = key.public_key()
            started = self.client.post(f"{url}/preview/runs", headers={"X-Office-Action": "preview-start"},
                                       json={"profile": "vite-static-v1", **query}).json()
            run_id = started["run_id"]
            hostname = f"{run_id}.{origin}"
            payload = {"run_id": run_id, "host": hostname}
            self.assertIsNone(self.client.get(f"{url}/preview", params=query).json()["open_url"])
            self.assertEqual(self.client.post(access, json=payload, headers=signed()).status_code, 404)
            self.client.post("/api/internal/preview/claim", headers=host_auth)
            proof = {**query, "run_id": run_id, "builder_image_id": image, "output_sha256": "1" * 64}
            for outcome in ("built", "healthy"):
                self.assertEqual(self.client.post("/api/internal/preview/report", headers=host_auth,
                                                  json={**proof, "outcome": outcome}).status_code, 200)
            self.assertEqual(self.client.get(f"{url}/preview", params=query).json()["open_url"], f"https://{hostname}/")
            self.assertIsNone(self.client.get(f"{url}/preview", params={"content_sha256": "2" * 64}).json()["open_url"])
            self.assertEqual(self.client.post(access, json=payload, headers={**host_auth, "Cookie": "office_github_session=fixture"}).status_code, 401)
            self.assertEqual(self.client.post(access, json=payload, headers=signed(aud="office-audience")).status_code, 401)
            self.assertEqual(self.client.post(access, json=payload, headers=signed(exp=int(time()) - 1)).status_code, 401)
            self.assertEqual(self.client.post(access, json=payload, headers=signed(email="other@example.org")).status_code, 403)
            self.assertEqual(self.client.post(access, json={**payload, "host": "office.example.org"}, headers=signed()).status_code, 404)
            granted = self.client.post(access, json=payload, headers=signed())
            self.assertEqual(granted.status_code, 200, granted.text)
            self.assertEqual(granted.json()["output_sha256"], proof["output_sha256"])

            with patch.object(lifecycle, "time", return_value=started["expires_at"]):
                self.assertEqual(self.client.post(access, json=payload, headers=signed()).status_code, 404)
            self.repositories[self.first.project_id] = self.first.model_copy(update={"preview_builder_image_id": "sha256:" + "d" * 64})
            self.assertEqual(self.client.post(access, json=payload, headers=signed()).status_code, 404)
            self.repositories[self.first.project_id] = self.first.model_copy(update={"preview_builder_image_id": image})
            self.client.post(f"{url}/preview/runs/{run_id}/stop", headers={"X-Office-Action": "preview-stop"})
            self.assertEqual(self.client.post(access, json=payload, headers=signed()).status_code, 404)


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
