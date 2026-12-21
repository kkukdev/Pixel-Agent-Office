"""GitHub App JWT 인증, 저장소 범위 제한 설치 토큰 발급 및 HTTP 클라이언트 관리 모듈"""

import os
from collections.abc import Generator
from contextlib import contextmanager
from importlib import import_module
from time import time
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

import httpx2
import jwt
from pydantic import BaseModel, Field, TypeAdapter

from app.core.paths import PROJECT_ROOT
from app.projects.repository_settings import AllowedRepository, load_allowed_repositories


PRIVATE_KEY_PATH = PROJECT_ROOT / "secrets" / "github-app.pem"


def create_app_jwt() -> str:
    """GitHub App 자체 인증에 사용할 단기 RS256 JWT 발급

    Returns:
        서명된 GitHub App JWT 문자열

    Raises:
        RuntimeError: `GITHUB_APP_ID`가 양의 정수 문자열이 아닌 경우 발생
    """
    app_id = os.getenv("GITHUB_APP_ID", "").strip()

    if not app_id.isascii() or not app_id.isdecimal() or int(app_id) <= 0:
        raise RuntimeError("GITHUB_APP_ID에 숫자 App ID를 설정해 주세요.")

    now = int(time())
    claims = {
        # 서버와 GitHub 간 시계 오차 보정을 위해 발급 시각을 60초 앞당김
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
    """단일 저장소로 범위를 제한한 설치 토큰 발급 및 실제 접근 범위 교차 검증

    Args:
        client: GitHub REST API HTTP 클라이언트
        repository: 대상 허용 저장소 설정
        read_contents: 원본 diff 조회용 `contents: read` 권한 포함 여부
        write_pull_requests: PR 리뷰 게시용 `pull_requests: write` 권한 요청 여부

    Returns:
        `(repository_api_path, auth_headers)` 튜플

    Raises:
        RuntimeError: 발급된 설치 토큰의 접근 저장소 범위가 설정과 불일치할 때 발생
    """
    permissions = {"pull_requests": "write" if write_pull_requests else "read"}

    # 원본 diff 조회 시에만 저장소 내용 읽기 권한 추가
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

    # GitHub 응답의 현재 소유자·저장소명 기준으로 안전한 URL 경로 생성
    owner = quote(repositories[0]["owner"]["login"], safe="")
    name = quote(repositories[0]["name"], safe="")

    return f"/repos/{owner}/{name}", auth_headers


def _github_client() -> httpx2.Client:
    """GitHub REST API 공통 헤더와 타임아웃이 적용된 HTTP 클라이언트 생성

    Returns:
        기본 URL·버전 헤더가 설정된 `httpx2.Client`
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
    """GitHub 리소스 양의 정수 ID 검증 모델"""

    id: int = Field(gt=0, strict=True)


_resource_ids = TypeAdapter(list[GitHubResourceId])


def list_user_repository_pairs(
    access_token: str,
    configured_installation_ids: set[int],
) -> set[tuple[int, int]]:
    """사용자 OAuth 토큰으로 접근 가능한 `(installation_id, repo_id)` 쌍 전체 조회

    Args:
        access_token: 로그인 관리자 GitHub OAuth 액세스 토큰
        configured_installation_ids: 서버 허용 목록에 등록된 App 설치 ID 집합

    Returns:
        사용자와 서버 설정 모두에 해당하는 `(installation_id, repo_id)` 집합
    """
    if not configured_installation_ids:
        return set()

    headers = {"Authorization": f"Bearer {access_token}"}

    with _github_client() as client:
        def read_ids(path: str, key: str) -> set[int]:
            """페이지네이션을 끝까지 순회하며 지정 키 배열의 리소스 ID 집합 수집"""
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
    """요청한 프로젝트가 서버 허용 저장소 목록에 없을 때 발생하는 예외"""


@contextmanager
def _open_project(
    project_id: str,
    *,
    read_contents: bool = False,
    write_pull_requests: bool = False,
    expected_repo_id: int | None = None,
    expected_installation_id: int | None = None,
) -> Generator[tuple[httpx2.Client, str, dict[str, str]]]:
    """허용 프로젝트 검증 후 최소 권한 설치 토큰과 API 클라이언트 제공

    Args:
        project_id: 대상 오피스 프로젝트 ID
        read_contents: 저장소 내용 읽기 권한 요청 여부
        write_pull_requests: PR 쓰기 권한 요청 여부
        expected_repo_id: 작업에 기록된 기대 저장소 ID
        expected_installation_id: 작업에 기록된 기대 App 설치 ID

    Yields:
        `(client, repository_path, auth_headers)` 튜플

    Raises:
        UnknownProjectError: 프로젝트가 허용 목록에 없는 경우 발생
        ValueError: 저장소 ID 또는 App 설치 ID가 현재 설정과 불일치할 때 발생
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


if TYPE_CHECKING:
    from app.infrastructure.github.github_pull_requests import (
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
    from app.infrastructure.github.github_review_publisher import (
        GitHubReviewPublicationError,
        sanitize_review_markdown,
        sync_pull_request_review,
    )

# 기존 import 호환을 위한 PR 조회·리뷰 게시 심볼 지연 재노출 매핑(순환 임포트 방지)
_COMPAT_EXPORTS: dict[str, str] = {
    "PullRequestDiff": "app.infrastructure.github.github_pull_requests",
    "PullRequestFile": "app.infrastructure.github.github_pull_requests",
    "PullRequestFiles": "app.infrastructure.github.github_pull_requests",
    "PullRequestHeadChangedError": "app.infrastructure.github.github_pull_requests",
    "PullRequestSummary": "app.infrastructure.github.github_pull_requests",
    "list_open_pull_requests": "app.infrastructure.github.github_pull_requests",
    "pull_request_exists": "app.infrastructure.github.github_pull_requests",
    "read_pull_request_diff": "app.infrastructure.github.github_pull_requests",
    "read_pull_request_files": "app.infrastructure.github.github_pull_requests",
    "GitHubReviewPublicationError": "app.infrastructure.github.github_review_publisher",
    "sanitize_review_markdown": "app.infrastructure.github.github_review_publisher",
    "sync_pull_request_review": "app.infrastructure.github.github_review_publisher",
}


def __getattr__(name: str) -> Any:
    """하위 호환 재노출 심볼을 최초 접근 시 지연 임포트해 반환

    Args:
        name: 조회할 모듈 속성 이름

    Returns:
        대상 통합 모듈에서 가져온 심볼 객체

    Raises:
        AttributeError: 정의되지 않은 속성을 조회할 때 발생
    """
    module_path = _COMPAT_EXPORTS.get(name)
    if module_path is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(module_path), name)
    globals()[name] = value
    return value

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
