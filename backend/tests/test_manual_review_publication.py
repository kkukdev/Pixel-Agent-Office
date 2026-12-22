"""내부 PR 리뷰 보고서 GitHub 수동 게시 및 중복 방지 회귀 검증 테스트.

실행 명령 (프로젝트 루트 기준):
    uv run --directory backend python -m unittest discover -s tests -v
"""

from __future__ import annotations

from contextlib import ExitStack, contextmanager
import json
import pathlib
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import httpx2
from sqlalchemy import create_engine, event, text

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core import database as app_database  # noqa: E402
from app.modules.auth.github_auth import GitHubSession, require_github_session  # noqa: E402
from app.infrastructure.github import github_app, github_client, github_pull_requests  # noqa: E402
from app.infrastructure.github.github_review_publisher import GitHubReviewPublicationError, sync_pull_request_review  # noqa: E402
from app.main import app, get_reviewable_repositories  # noqa: E402
from app.modules.projects.repository_settings import AllowedRepository  # noqa: E402
from app.modules.tasks import task_repository  # noqa: E402
from app.modules.reviews import external_execution_repository, publication_service  # noqa: E402
from app.modules.reviews import review_publication_repository  # noqa: E402
from app.modules.reviews import review_runner  # noqa: E402
from app.tasks import (  # noqa: E402
    task_leases,
)
from app.modules.reviews.external_execution_repository import (  # noqa: E402
    confirm_external_execution,
    discard_unsubmitted_external_execution,
    reserve_manual_external_execution,
)
from app.modules.reviews.publication_service import publish_review_report  # noqa: E402
from app.modules.reviews.review_publication_repository import (  # noqa: E402
    extract_report_commit_shas,
    save_review_publication_commits,
    snapshot_review_publication,
)
from app.modules.tasks.task_repository import (  # noqa: E402
    ClaimedReviewTask,
    claim_review_task,
    create_review_task,
    finish_review_task,
)


BASE_SHA = "1" * 40
HEAD_SHA = "2" * 40
OTHER_SHA = "3" * 40
REPO_ID = 1001
INSTALLATION_ID = 2002
PROJECT_ID = "pixel-agent-office"
PULL_NUMBER = 17


class _FakeGitHubResponse:
    def __init__(self, status_code: int, payload: object, method: str = "GET", path: str = "") -> None:
        self.status_code = status_code
        self._payload = payload
        self.links: dict[str, object] = {}
        self.request = httpx2.Request(method, f"https://api.github.com{path}")

    def json(self) -> object:
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx2.HTTPStatusError(
                f"HTTP {self.status_code}",
                request=self.request,
                response=httpx2.Response(
                    self.status_code,
                    request=self.request,
                    content=json.dumps(self._payload).encode("utf-8"),
                ),
            )


class _FakeGitHubClient:
    def __init__(
        self,
        *,
        visibility: str = "public",
        repo_id: int = REPO_ID,
        pr_state: str = "open",
        pr_base_sha: str = BASE_SHA,
        pr_head_sha: str = HEAD_SHA,
        pr_repo_id: int | None = None,
        post_error: Exception | None = None,
        post_review_id: int = 9901,
        existing_reviews: list[dict[str, object]] | None = None,
    ) -> None:
        self.visibility = visibility
        self.repo_id = repo_id
        self.pr_state = pr_state
        self.pr_base_sha = pr_base_sha
        self.pr_head_sha = pr_head_sha
        self.pr_repo_id = repo_id if pr_repo_id is None else pr_repo_id
        self.post_error = post_error
        self.post_review_id = post_review_id
        self.existing_reviews = list(existing_reviews or [])
        self.posted_bodies: list[dict[str, object]] = []
        self.get_calls: list[str] = []

    def get(
        self,
        path: str,
        *,
        headers: dict[str, str] | None = None,
        params: dict[str, object] | None = None,
    ) -> _FakeGitHubResponse:
        del headers, params
        self.get_calls.append(path)
        repo_path = f"/repos/kkukdev/{PROJECT_ID}"
        if path == repo_path:
            return _FakeGitHubResponse(
                200,
                {"id": self.repo_id, "visibility": self.visibility},
                path=path,
            )
        if path == f"{repo_path}/pulls/{PULL_NUMBER}":
            return _FakeGitHubResponse(
                200,
                {
                    "state": self.pr_state,
                    "base": {"sha": self.pr_base_sha, "repo": {"id": self.pr_repo_id}},
                    "head": {"sha": self.pr_head_sha},
                },
                path=path,
            )
        if path == "/app":
            return _FakeGitHubResponse(200, {"slug": "pixel-office-bot"}, path=path)
        if path == f"{repo_path}/pulls/{PULL_NUMBER}/reviews":
            return _FakeGitHubResponse(200, self.existing_reviews, path=path)
        raise AssertionError(f"예상하지 못한 GitHub GET 요청: {path}")

    def post(
        self,
        path: str,
        *,
        headers: dict[str, str] | None = None,
        json: dict[str, object] | None = None,
    ) -> _FakeGitHubResponse:
        del headers
        if path != f"/repos/kkukdev/{PROJECT_ID}/pulls/{PULL_NUMBER}/reviews":
            raise AssertionError(f"예상하지 못한 GitHub POST 요청: {path}")
        if self.post_error is not None:
            raise self.post_error
        assert json is not None
        self.posted_bodies.append(json)
        return _FakeGitHubResponse(200, {"id": self.post_review_id}, method="POST", path=path)


def _fake_open_project(client: _FakeGitHubClient):
    @contextmanager
    def _cm(
        project_id: str,
        *,
        write_pull_requests: bool = False,
        expected_repo_id: int | None = None,
        expected_installation_id: int | None = None,
    ):
        del write_pull_requests, expected_repo_id, expected_installation_id
        yield client, f"/repos/kkukdev/{project_id}", {"Authorization": "token test-installation-token"}

    return _cm


class GitHubAppCompatibilityTests(unittest.TestCase):
    """기존 GitHub App import 경로의 클라이언트 및 PR 심볼 호환 검증"""

    def test_legacy_app_exports_reference_canonical_symbols(self) -> None:
        """인증 구현 분리 이후에도 기존 import가 동일 함수와 예외 타입을 참조하는지 확인"""
        from app.integrations import github_app as legacy_github_app

        self.assertIs(legacy_github_app, github_app)
        self.assertIs(legacy_github_app.create_app_jwt, github_client.create_app_jwt)
        self.assertIs(legacy_github_app.list_open_pull_requests, github_pull_requests.list_open_pull_requests)
        self.assertIs(legacy_github_app.sync_pull_request_review, sync_pull_request_review)
        self.assertIs(legacy_github_app.GitHubReviewPublicationError, GitHubReviewPublicationError)


class SyncPullRequestReviewVisibilityTests(unittest.TestCase):
    def test_automatic_publication_reuses_prepared_report_and_preserves_error_modes(self) -> None:
        """게시 재시도 시 준비된 보고서를 재사용하고 both 모드의 내부 결과 보존 확인"""
        task = ClaimedReviewTask("fixture-task", REPO_ID, PULL_NUMBER, "fixture-lease", "B")
        repository = AllowedRepository(project_id=PROJECT_ID, repo_id=REPO_ID, installation_id=INSTALLATION_ID)
        error = GitHubReviewPublicationError("github_publish_unconfirmed")
        with (
            patch.object(publication_service, "prepare_review_publication") as prepare,
            patch.object(publication_service, "_publish_claimed_review", side_effect=error) as publish,
        ):
            for mode, result, error_code in (("both", "fixture report", None), ("github", None, error.code)):
                with self.subTest(mode=mode):
                    outcome = publication_service.resolve_automatic_publication(
                        task, repository, mode=mode, was_prepared=True,
                        base_sha=BASE_SHA, head_sha=HEAD_SHA, report_markdown="fixture report",
                    )
                    self.assertEqual(outcome.result_markdown, result)
                    self.assertEqual(outcome.error_code, error_code)
                    self.assertEqual(outcome.publication_error, error.code)
            prepare.assert_not_called()
            self.assertEqual(publish.call_count, 2)
            publish.assert_called_with(task, repository, base_sha=BASE_SHA, head_sha=HEAD_SHA, report_markdown="fixture report")

    def test_auto_publish_keeps_private_restriction_while_manual_allows_public(self) -> None:
        """자동 게시(allow_public=False)는 공개 저장소를 차단하고, 수동 게시(allow_public=True)만 허용해야 한다."""
        public_client = _FakeGitHubClient(visibility="public")
        with patch.object(github_client, "_open_project", _fake_open_project(public_client)):
            with self.assertRaises(GitHubReviewPublicationError) as auto_ctx:
                sync_pull_request_review(
                    PROJECT_ID,
                    PULL_NUMBER,
                    repo_id=REPO_ID,
                    installation_id=INSTALLATION_ID,
                    base_sha=BASE_SHA,
                    head_sha=HEAD_SHA,
                    execution_id="exec-auto-1",
                    report="리뷰 본문 @alice ![alt](https://x) <img src=x>",
                )
            self.assertEqual(auto_ctx.exception.code, "github_publish_visibility")
            self.assertEqual(public_client.posted_bodies, [])

            review_id, url = sync_pull_request_review(
                PROJECT_ID,
                PULL_NUMBER,
                repo_id=REPO_ID,
                installation_id=INSTALLATION_ID,
                base_sha=BASE_SHA,
                head_sha=HEAD_SHA,
                execution_id="exec-manual-1",
                report="리뷰 본문 @alice ![alt](https://x) <img src=x>",
                allow_public=True,
            )

        self.assertEqual(review_id, "9901")
        self.assertEqual(
            url,
            f"https://github.com/kkukdev/{PROJECT_ID}/pull/{PULL_NUMBER}#pullrequestreview-9901",
        )
        self.assertEqual(len(public_client.posted_bodies), 1)
        posted_body = str(public_client.posted_bodies[0]["body"])
        self.assertTrue(posted_body.startswith("<!-- pixel-agent-office-review:exec-manual-1 -->\n\n"))
        self.assertIn("＠alice", posted_body)
        self.assertIn("！[alt](https://x)", posted_body)
        self.assertIn("&lt;img src=x>", posted_body)

    def test_manual_publish_still_rejects_unexpected_visibility_or_changed_pr(self) -> None:
        """allow_public=True여도 unknown visibility, repo_id 불일치, HEAD/상태 변경은 차단해야 한다."""
        internal_repo_client = _FakeGitHubClient(visibility="internal")
        with patch.object(github_client, "_open_project", _fake_open_project(internal_repo_client)):
            with self.assertRaises(GitHubReviewPublicationError) as ctx:
                sync_pull_request_review(
                    PROJECT_ID,
                    PULL_NUMBER,
                    repo_id=REPO_ID,
                    installation_id=INSTALLATION_ID,
                    base_sha=BASE_SHA,
                    head_sha=HEAD_SHA,
                    execution_id="exec-vis-2",
                    report="review",
                    allow_public=True,
                )
        self.assertEqual(ctx.exception.code, "github_publish_visibility")

        changed_head_client = _FakeGitHubClient(visibility="public", pr_head_sha=OTHER_SHA)
        with patch.object(github_client, "_open_project", _fake_open_project(changed_head_client)):
            with self.assertRaises(GitHubReviewPublicationError) as head_ctx:
                sync_pull_request_review(
                    PROJECT_ID,
                    PULL_NUMBER,
                    repo_id=REPO_ID,
                    installation_id=INSTALLATION_ID,
                    base_sha=BASE_SHA,
                    head_sha=HEAD_SHA,
                    execution_id="exec-head-1",
                    report="review",
                    allow_public=True,
                )
        self.assertEqual(head_ctx.exception.code, "github_publish_pr_changed")
        self.assertEqual(changed_head_client.posted_bodies, [])

        closed_pr_client = _FakeGitHubClient(visibility="public", pr_state="closed")
        with patch.object(github_client, "_open_project", _fake_open_project(closed_pr_client)):
            with self.assertRaises(GitHubReviewPublicationError) as closed_ctx:
                sync_pull_request_review(
                    PROJECT_ID,
                    PULL_NUMBER,
                    repo_id=REPO_ID,
                    installation_id=INSTALLATION_ID,
                    base_sha=BASE_SHA,
                    head_sha=HEAD_SHA,
                    execution_id="exec-closed-1",
                    report="review",
                    allow_public=True,
                )
        self.assertEqual(closed_ctx.exception.code, "github_publish_pr_changed")


class ManualReviewPublicationDbTests(unittest.TestCase):
    _template_dir: tempfile.TemporaryDirectory[str]
    _template_db: pathlib.Path

    @classmethod
    def setUpClass(cls) -> None:
        cls._template_dir = tempfile.TemporaryDirectory()
        cls._template_db = pathlib.Path(cls._template_dir.name) / "template.sqlite3"
        cfg = Config(str(BACKEND_DIR / "alembic.ini"))
        cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
        cfg.set_main_option("sqlalchemy.url", f"sqlite+pysqlite:///{cls._template_db.as_posix()}")
        command.upgrade(cfg, "head")

    @classmethod
    def tearDownClass(cls) -> None:
        cls._template_dir.cleanup()

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self._db_path = pathlib.Path(self._tmpdir.name) / "test.sqlite3"
        shutil.copyfile(self._template_db, self._db_path)

        self.test_engine = create_engine(
            f"sqlite+pysqlite:///{self._db_path.as_posix()}",
            connect_args={"autocommit": False, "check_same_thread": False},
        )
        event.listen(self.test_engine, "connect", app_database.enable_foreign_keys)

        self._stack = ExitStack()
        for mod in (
            app_database,
            external_execution_repository,
            review_publication_repository,
            review_runner,
            task_leases,
            task_repository,
        ):
            self._stack.enter_context(patch.object(mod, "engine", self.test_engine))
        self._stack.enter_context(patch.object(github_client, "create_app_jwt", return_value="test-app-jwt"))

        self.repo = AllowedRepository(
            project_id=PROJECT_ID,
            repo_id=REPO_ID,
            installation_id=INSTALLATION_ID,
            review_publish_mode="internal",
        )
        self._original_overrides = dict(app.dependency_overrides)
        app.dependency_overrides[require_github_session] = lambda: GitHubSession(
            session_id="sess-1",
            access_token="gho_test",
            login="kkukdev",
            expires_at=9999999999.0,
        )
        app.dependency_overrides[get_reviewable_repositories] = lambda: {PROJECT_ID: self.repo}
        self.client = TestClient(app)

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(self._original_overrides)
        self._stack.close()
        self.test_engine.dispose()
        self._tmpdir.cleanup()

    def _insert_review_task(
        self,
        *,
        status: str = "completed",
        result_markdown: str | None = None,
        publication_mode: str | None = "internal",
        save_commits: bool = True,
        github_url: str | None = None,
    ) -> str:
        task_id = create_review_task(REPO_ID, PULL_NUMBER, permission_mode="B")
        default_markdown = (
            f"## PR #{PULL_NUMBER} 리뷰\n\n"
            f"- Base: `{BASE_SHA}`\n"
            f"- Head: `{HEAD_SHA}`\n\n"
            "### 주요 변경사항 요약\n\n정상입니다."
        )
        markdown = default_markdown if result_markdown is None else result_markdown
        if status == "queued":
            return task_id

        with self.test_engine.begin() as connection:
            claimed = claim_review_task(connection, task_id)
        self.assertIsNotNone(claimed)
        assert claimed is not None

        if status == "running":
            return task_id

        if publication_mode is not None:
            snapshot_review_publication(claimed, self.repo)
            if save_commits:
                save_review_publication_commits(claimed, base_sha=BASE_SHA, head_sha=HEAD_SHA)
            if publication_mode != "internal":
                with self.test_engine.begin() as connection:
                    connection.execute(
                        text("UPDATE github_review_publications SET mode = :mode WHERE task_id = :id"),
                        {"mode": publication_mode, "id": task_id},
                    )

        with self.test_engine.begin() as connection:
            finished = finish_review_task(
                connection,
                claimed.task_id,
                lease_token=claimed.lease_token,
                result_markdown=markdown if status == "completed" else None,
                error_code="failed" if status == "failed" else None,
                github_review_url=github_url,
            )
        self.assertTrue(finished)
        return task_id

    def test_internal_review_saves_commit_shas_and_extracts_from_legacy_report(self) -> None:
        """internal 모드 완료 시 커밋 SHA를 보존하고, 미저장 과거 보고서에서도 정규식으로 추출해야 한다."""
        task_id = create_review_task(REPO_ID, PULL_NUMBER, permission_mode="B")
        with self.test_engine.begin() as connection:
            claimed = claim_review_task(connection, task_id)
        assert isinstance(claimed, ClaimedReviewTask)
        snapshot_review_publication(claimed, self.repo)
        save_review_publication_commits(claimed, base_sha=BASE_SHA, head_sha=HEAD_SHA)

        with self.test_engine.connect() as connection:
            row = connection.execute(
                text("SELECT mode, base_sha, head_sha, github_url FROM github_review_publications WHERE task_id = :id"),
                {"id": task_id},
            ).mappings().one()
        self.assertEqual(dict(row), {"mode": "internal", "base_sha": BASE_SHA, "head_sha": HEAD_SHA, "github_url": None})

        self.assertEqual(
            extract_report_commit_shas(f"- Base: `{BASE_SHA}`\n- Head: `{HEAD_SHA}`"),
            (BASE_SHA, HEAD_SHA),
        )
        self.assertIsNone(extract_report_commit_shas("커밋 해시 없는 보고서"))

    def test_manual_external_execution_idempotency_and_abort_rotation(self) -> None:
        """전송 전 중단은 예약을 폐기해 새 ID를 발급하고, 전송 후 불확실/완료는 동일 ID로 중복 게시를 차단해야 한다."""
        task_id = self._insert_review_task()

        first = reserve_manual_external_execution(
            task_id,
            target_repo_id=REPO_ID,
            action="github.publish_pull_request_review",
            operation_key=task_id,
        )
        self.assertIsNotNone(first)
        assert first is not None
        self.assertEqual(first.state, "reserved")

        # POST 전 공개 범위/커밋 변경 오류로 중단된 경우 -> 예약 폐기 후 다음 시도에 새 execution_id 발급
        self.assertTrue(discard_unsubmitted_external_execution(first.execution_id, target_repo_id=REPO_ID))
        second = reserve_manual_external_execution(
            task_id,
            target_repo_id=REPO_ID,
            action="github.publish_pull_request_review",
            operation_key=task_id,
        )
        assert second is not None
        self.assertEqual(second.state, "reserved")
        self.assertNotEqual(second.execution_id, first.execution_id)

        # POST 이후 네트워크 끊김 등으로 미확인 상태가 남은 경우 -> needs_check로 동일 execution_id 유지
        third = reserve_manual_external_execution(
            task_id,
            target_repo_id=REPO_ID,
            action="github.publish_pull_request_review",
            operation_key=task_id,
        )
        assert third is not None
        self.assertEqual(third.state, "needs_check")
        self.assertEqual(third.execution_id, second.execution_id)

        # 완료 확정 뒤 재요청 시 completed 상태와 confirmed external_id를 반환하고 추가 POST 없이 기존 URL 반환
        self.assertTrue(confirm_external_execution(third.execution_id, target_repo_id=REPO_ID, external_id="777"))
        fourth = reserve_manual_external_execution(
            task_id,
            target_repo_id=REPO_ID,
            action="github.publish_pull_request_review",
            operation_key=task_id,
        )
        assert fourth is not None
        self.assertEqual(fourth.state, "completed")
        self.assertEqual(fourth.external_id, "777")

        fake_client = _FakeGitHubClient(visibility="public")
        with patch.object(github_client, "_open_project", _fake_open_project(fake_client)):
            url = publish_review_report(
                task_id=task_id,
                project_id=PROJECT_ID,
                pull_number=PULL_NUMBER,
                target_repo_id=REPO_ID,
                installation_id=INSTALLATION_ID,
                base_sha=BASE_SHA,
                head_sha=HEAD_SHA,
                report_markdown="본문",
                execution=fourth,
                allow_public=True,
            )
        self.assertEqual(url, f"https://github.com/kkukdev/{PROJECT_ID}/pull/{PULL_NUMBER}#pullrequestreview-777")
        self.assertEqual(fake_client.posted_bodies, [])

    def test_manual_publish_endpoint_lifecycle_and_duplicate_guard(self) -> None:
        """수동 게시 API는 헤더/상태 검증 후 공개 PR 게시·URL 저장·중복 차단을 수행해야 한다."""
        task_id = self._insert_review_task()

        missing_header = self.client.post(f"/api/tasks/{task_id}/review-publication")
        self.assertEqual(missing_header.status_code, 403)

        fake_client = _FakeGitHubClient(visibility="public", post_review_id=5501)
        with patch.object(github_client, "_open_project", _fake_open_project(fake_client)):
            published = self.client.post(
                f"/api/tasks/{task_id}/review-publication",
                headers={"X-Office-Action": "task-review-publish"},
            )
        self.assertEqual(published.status_code, 200)
        expected_url = f"https://github.com/kkukdev/{PROJECT_ID}/pull/{PULL_NUMBER}#pullrequestreview-5501"
        self.assertEqual(
            published.json(),
            {"mode": "internal", "github_url": expected_url, "error_code": None},
        )
        self.assertEqual(len(fake_client.posted_bodies), 1)

        with self.test_engine.connect() as connection:
            task_row = connection.execute(
                text("SELECT result_markdown FROM tasks WHERE task_id = :id"),
                {"id": task_id},
            ).mappings().one()
        self.assertIn("주요 변경사항 요약", task_row["result_markdown"])

        # 이미 github_url이 저장된 보고서는 재요청 시 409로 차단
        duplicate = self.client.post(
            f"/api/tasks/{task_id}/review-publication",
            headers={"X-Office-Action": "task-review-publish"},
        )
        self.assertEqual(duplicate.status_code, 409)

    def test_manual_publish_endpoint_handles_changed_pr_and_unconfirmed_retry_recovery(self) -> None:
        """PR 변경 시 409와 error_code를 저장하고, POST 후 불확실 실패는 재시도 시 기존 리뷰를 찾아 복구해야 한다."""
        changed_task_id = self._insert_review_task()
        changed_client = _FakeGitHubClient(visibility="public", pr_head_sha=OTHER_SHA)
        with patch.object(github_client, "_open_project", _fake_open_project(changed_client)):
            resp = self.client.post(
                f"/api/tasks/{changed_task_id}/review-publication",
                headers={"X-Office-Action": "task-review-publish"},
            )
        self.assertEqual(resp.status_code, 409)
        with self.test_engine.connect() as connection:
            pub_row = connection.execute(
                text("SELECT error_code, github_url FROM github_review_publications WHERE task_id = :id"),
                {"id": changed_task_id},
            ).mappings().one()
        self.assertEqual(pub_row["error_code"], "github_publish_pr_changed")
        self.assertIsNone(pub_row["github_url"])

        # 미저장 과거 보고서(커밋 해시만 본문에 포함)에서 1차 POST 응답 타임아웃 -> 2차 재시도에서 마커로 기존 리뷰 복구
        legacy_task_id = self._insert_review_task(save_commits=False)
        failing_client = _FakeGitHubClient(
            visibility="public",
            post_error=httpx2.ReadTimeout("timeout after post"),
        )
        with patch.object(github_client, "_open_project", _fake_open_project(failing_client)):
            first_try = self.client.post(
                f"/api/tasks/{legacy_task_id}/review-publication",
                headers={"X-Office-Action": "task-review-publish"},
            )
        self.assertEqual(first_try.status_code, 502)

        with self.test_engine.connect() as connection:
            exec_row = connection.execute(
                text("SELECT execution_id, external_id, confirmed_at FROM external_executions WHERE task_id = :id"),
                {"id": legacy_task_id},
            ).mappings().one()
        self.assertIsNone(exec_row["external_id"])
        self.assertIsNone(exec_row["confirmed_at"])

        marker = f"<!-- pixel-agent-office-review:{exec_row['execution_id']} -->"
        recovery_client = _FakeGitHubClient(
            visibility="public",
            existing_reviews=[
                {
                    "id": 8842,
                    "user": {"login": "pixel-office-bot[bot]", "type": "Bot"},
                    "state": "COMMENTED",
                    "commit_id": HEAD_SHA,
                    "body": f"{marker}\n\nrecovered body",
                }
            ],
        )
        with patch.object(github_client, "_open_project", _fake_open_project(recovery_client)):
            recovered = self.client.post(
                f"/api/tasks/{legacy_task_id}/review-publication",
                headers={"X-Office-Action": "task-review-publish"},
            )
        self.assertEqual(recovered.status_code, 200)
        self.assertEqual(
            recovered.json(),
            {
                "mode": "internal",
                "github_url": f"https://github.com/kkukdev/{PROJECT_ID}/pull/{PULL_NUMBER}#pullrequestreview-8842",
                "error_code": None,
            },
        )
        self.assertEqual(recovery_client.posted_bodies, [])
        with self.test_engine.connect() as connection:
            confirmed_row = connection.execute(
                text("SELECT external_id, confirmed_at FROM external_executions WHERE task_id = :id"),
                {"id": legacy_task_id},
            ).mappings().one()
        self.assertEqual(confirmed_row["external_id"], "8842")
        self.assertIsNotNone(confirmed_row["confirmed_at"])
