import os
from collections.abc import Generator
from contextlib import contextmanager
from time import time
from urllib.parse import quote

import httpx2
import jwt
from pydantic import BaseModel, Field, TypeAdapter

from app.paths import PROJECT_ROOT
from app.projects.repository_settings import AllowedRepository, load_allowed_repositories


PRIVATE_KEY_PATH = PROJECT_ROOT / "secrets" / "github-app.pem"


def create_app_jwt() -> str:
    """
    GitHub에 앱 자체로 인증할 때 사용할 짧은 수명의 JWT를 발급
    """
    app_id = os.getenv("GITHUB_APP_ID", "").strip()

    if not app_id.isascii() or not app_id.isdecimal() or int(app_id) <= 0:
        raise RuntimeError("GITHUB_APP_ID에 숫자 App ID를 설정해 주세요.")

    now = int(time())
    claims = {
        # 서버와 GitHub의 시계 차이를 고려해 발급 시각을 60초 이전으로 설정
        "iat": now - 60,
        "exp": now + 8 * 60,
        "iss": app_id,
    }

    return jwt.encode(claims, PRIVATE_KEY_PATH.read_bytes(), algorithm="RS256")


def _get_repository_access(
    client: httpx2.Client,
    repository: AllowedRepository,
    *,
    read_contents: bool = False,
    write_pull_requests: bool = False,
) -> tuple[str, dict[str, str]]:
    """
    저장소 한 곳으로 제한한 토큰을 발급하고 실제 접근 범위를 확인
    """
    permissions = {"pull_requests": "write" if write_pull_requests else "read"}

    # 원본 diff를 조회할 때만 저장소 내용 읽기 권한을 요청
    if read_contents:
        permissions["contents"] = "read"

    response = client.post(
        f"/app/installations/{repository.installation_id}/access_tokens",
        headers={"Authorization": f"Bearer {create_app_jwt()}"},
        json={
            "repository_ids": [repository.repo_id],
            "permissions": permissions,
        },
    )
    response.raise_for_status()

    auth_headers = {"Authorization": f"Bearer {response.json()['token']}"}

    scope_response = client.get("/installation/repositories", headers=auth_headers)
    scope_response.raise_for_status()

    scope = scope_response.json()
    repositories = scope["repositories"]

    if (
        scope["total_count"] != 1
        or len(repositories) != 1
        or repositories[0]["id"] != repository.repo_id
    ):
        raise RuntimeError("설치 토큰의 저장소 범위가 설정과 일치하지 않습니다.")

    # GitHub가 반환한 현재 소유자와 저장소 이름으로 PR API 경로 생성
    owner = quote(repositories[0]["owner"]["login"], safe="")
    name = quote(repositories[0]["name"], safe="")

    return f"/repos/{owner}/{name}", auth_headers


def _github_client() -> httpx2.Client:
    """
    GitHub REST API에 공통 설정으로 연결할 클라이언트를 생성
    """
    return httpx2.Client(
        base_url="https://api.github.com",
        headers={
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2026-03-10",
        },
        timeout=10,
    )


class GitHubResourceId(BaseModel):
    id: int = Field(gt=0, strict=True)


_resource_ids = TypeAdapter(list[GitHubResourceId])


def list_user_repository_pairs(
    access_token: str,
    configured_installation_ids: set[int],
) -> set[tuple[int, int]]:
    """
    사용자가 접근할 수 있는 (설치 ID, 저장소 ID) 쌍을 조회
    """
    if not configured_installation_ids:
        return set()

    headers = {"Authorization": f"Bearer {access_token}"}

    with _github_client() as client:
        def read_ids(path: str, key: str) -> set[int]:
            ids: set[int] = set()
            page = 1

            while True:
                response = client.get(
                    path,
                    headers=headers,
                    params={"per_page": 100, "page": page},
                )
                response.raise_for_status()

                payload = response.json()
                items = payload.get(key) if isinstance(payload, dict) else None
                ids.update(item.id for item in _resource_ids.validate_python(items))

                if "next" not in response.links:
                    return ids

                page += 1

        installation_ids = read_ids("/user/installations", "installations")

        return {
            (installation_id, repo_id)
            for installation_id in installation_ids & configured_installation_ids
            for repo_id in read_ids(
                f"/user/installations/{installation_id}/repositories",
                "repositories",
            )
        }


class UnknownProjectError(ValueError):
    """
    요청한 프로젝트가 서버의 허용 목록에 등록되지 않은 경우 발생
    """


@contextmanager
def _open_project(
    project_id: str,
    *,
    read_contents: bool = False,
    write_pull_requests: bool = False,
    expected_repo_id: int | None = None,
    expected_installation_id: int | None = None,
) -> Generator[tuple[httpx2.Client, str, dict[str, str]]]:
    """
    허용된 저장소의 API 경로와 작업에 필요한 최소 권한 인증 헤더를 제공
    """
    repository = load_allowed_repositories().get(project_id)
    if repository is None:
        raise UnknownProjectError("허용 목록에 등록되지 않은 프로젝트입니다.")

    if expected_repo_id is not None and repository.repo_id != expected_repo_id:
        raise ValueError("작업에 저장된 저장소 ID가 현재 프로젝트 설정과 일치하지 않습니다.")
    if expected_installation_id is not None and repository.installation_id != expected_installation_id:
        raise ValueError("작업에 저장된 App 설치 ID가 현재 프로젝트 설정과 일치하지 않습니다.")

    with _github_client() as client:
        repository_path, auth_headers = _get_repository_access(
            client,
            repository,
            read_contents=read_contents,
            write_pull_requests=write_pull_requests,
        )
        yield client, repository_path, auth_headers


# 기존 import 호환을 위해 분리된 PR 조회·리뷰 게시 심볼을 재노출한다.
from app.integrations.github_pull_requests import (  # noqa: E402
    PullRequestDiff,
    PullRequestFile,
    PullRequestFiles,
    PullRequestHeadChangedError,
    PullRequestSummary,
    list_open_pull_requests,
    pull_request_exists,
    read_pull_request_diff,
    read_pull_request_files,
)
from app.integrations.github_review_publisher import (  # noqa: E402
    GitHubReviewPublicationError,
    sanitize_review_markdown,
    sync_pull_request_review,
)

__all__ = [
    "GitHubResourceId",
    "GitHubReviewPublicationError",
    "PRIVATE_KEY_PATH",
    "PullRequestDiff",
    "PullRequestFile",
    "PullRequestFiles",
    "PullRequestHeadChangedError",
    "PullRequestSummary",
    "UnknownProjectError",
    "create_app_jwt",
    "list_open_pull_requests",
    "list_user_repository_pairs",
    "pull_request_exists",
    "read_pull_request_diff",
    "read_pull_request_files",
    "sanitize_review_markdown",
    "sync_pull_request_review",
]
