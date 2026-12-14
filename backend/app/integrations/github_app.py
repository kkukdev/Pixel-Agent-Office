import os
import re
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from time import time
from urllib.parse import quote

import httpx2
import jwt
from pydantic import BaseModel, TypeAdapter, Field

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


class PullRequestSummary(BaseModel):
    number: int
    title: str


_pull_request_list = TypeAdapter(list[PullRequestSummary])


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


def list_open_pull_requests(repository: AllowedRepository) -> list[PullRequestSummary]:
    """
    허용된 프로젝트의 열린 PR 번호와 제목을 조회
    """
    with _github_client() as client:
        repository_path, auth_headers = _get_repository_access(client, repository)

        response = client.get(
            f"{repository_path}/pulls",
            headers=auth_headers,
            params={
                "state": "open",
                "per_page": 20,
            },
        )
        response.raise_for_status()

        return _pull_request_list.validate_python(response.json())


def pull_request_exists(
    repository: AllowedRepository,
    pull_number: int,
) -> bool:
    """
    허용된 저장소에서 지정한 PR을 읽을 수 있는지 확인
    """
    with _github_client() as client:
        repository_path, auth_headers = _get_repository_access(client, repository)
        response = client.get(
            f"{repository_path}/pulls/{pull_number}",
            headers=auth_headers,
        )

        if response.status_code == 404:
            return False

        response.raise_for_status()

        return True


@dataclass(frozen=True)
class PullRequestDiff:
    base_sha: str
    head_sha: str
    diff: str


class PullRequestHeadChangedError(RuntimeError):
    """자동 리뷰가 등록된 HEAD와 GitHub의 현재 HEAD가 다르다."""


class GitHubReviewPublicationError(RuntimeError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _check_expected_head(head_sha: str, expected_head_sha: str | None) -> None:
    if expected_head_sha is not None and head_sha != expected_head_sha:
        raise PullRequestHeadChangedError("자동 리뷰 등록 이후 PR HEAD가 변경됐습니다.")


def _get_pull_request_shas(
        client: httpx2.Client,
        pull_path: str,
        auth_headers: dict[str, str],
) -> tuple[str, str]:
    """
    PR 상세 JSON에서 대상과 변경 브랜치의 커밋 SHA를 읽기
    """
    response = client.get(pull_path, headers=auth_headers)
    response.raise_for_status()

    pull_request = response.json()

    return pull_request["base"]["sha"], pull_request["head"]["sha"]


def read_pull_request_diff(
    project_id: str,
    pull_number: int,
    *,
    expected_repo_id: int | None = None,
    expected_installation_id: int | None = None,
    expected_head_sha: str | None = None,
) -> PullRequestDiff:
    """
    현재 PR의 diff와 조회 전후에 확인한 커밋 SHA를 반환
    """
    if pull_number < 1:
        raise ValueError("PR 번호는 1 이상이어야 합니다.")

    with _open_project(
        project_id,
        read_contents=True,
        expected_repo_id=expected_repo_id,
        expected_installation_id=expected_installation_id,
    ) as (client, repository_path, auth_headers):
        pull_path = f"{repository_path}/pulls/{pull_number}"
        before = _get_pull_request_shas(client, pull_path, auth_headers)
        _check_expected_head(before[1], expected_head_sha)

        response = client.get(
            pull_path,
            headers={**auth_headers, "Accept": "application/vnd.github.diff"}
        )
        response.raise_for_status()

        after = _get_pull_request_shas(client, pull_path, auth_headers)
        _check_expected_head(after[1], expected_head_sha)
        if before != after:
            raise RuntimeError("diff 조회 중 PR의 커밋이 변경됐습니다. 다시 조회해 주세요.")

        base_sha, head_sha = before

        return PullRequestDiff(
            base_sha=base_sha,
            head_sha=head_sha,
            diff=response.text
        )


class PullRequestFile(BaseModel):
    filename: str
    previous_filename: str | None = None
    status: str
    additions: int = Field(ge=0)
    deletions: int = Field(ge=0)
    patch: str | None = None


_pull_request_files = TypeAdapter(list[PullRequestFile])


@dataclass(frozen=True)
class PullRequestFiles:
    base_sha: str
    head_sha: str
    files: tuple[PullRequestFile, ...]


def read_pull_request_files(
    project_id: str,
    pull_number: int,
    *,
    expected_repo_id: int | None = None,
    expected_installation_id: int | None = None,
    expected_head_sha: str | None = None,
) -> PullRequestFiles:
    """파일별 변경을 모두 조회하고 조회 중 PR의 커밋이 바뀌었는지 확인한다."""
    if pull_number < 1:
        raise ValueError("PR 번호는 1 이상이어야 합니다.")

    with _open_project(
        project_id,
        expected_repo_id=expected_repo_id,
        expected_installation_id=expected_installation_id,
    ) as (client, repository_path, auth_headers):
        pull_path = f"{repository_path}/pulls/{pull_number}"

        response = client.get(pull_path, headers=auth_headers)
        response.raise_for_status()
        metadata = response.json()
        base_sha = metadata["base"]["sha"]
        head_sha = metadata["head"]["sha"]
        _check_expected_head(head_sha, expected_head_sha)
        changed_files = metadata["changed_files"]

        if changed_files > 3000:
            raise RuntimeError("PR 변경 파일 수가 GitHub 파일 조회 한도를 초과했습니다.")

        files: list[PullRequestFile] = []
        page = 1

        while True:
            response = client.get(
                f"{pull_path}/files",
                headers=auth_headers,
                params={"per_page": 100, "page": page},
            )
            response.raise_for_status()
            files.extend(_pull_request_files.validate_python(response.json()))

            if "next" not in response.links:
                break

            page += 1

        after = _get_pull_request_shas(client, pull_path, auth_headers)
        _check_expected_head(after[1], expected_head_sha)
        if after != (base_sha, head_sha):
            raise RuntimeError("파일 조회 중 PR의 커밋이 변경됐습니다. 다시 조회해 주세요.")

        if len(files) != changed_files or len({file.filename for file in files}) != changed_files:
            raise RuntimeError("GitHub에서 PR 변경 파일 전체를 조회하지 못했습니다.")

        return PullRequestFiles(base_sha, head_sha, tuple(files))


def sync_pull_request_review(
    project_id: str,
    pull_number: int,
    *,
    repo_id: int,
    installation_id: int,
    base_sha: str,
    head_sha: str,
    execution_id: str,
    report: str | None = None,
    confirmed_id: str | None = None,
    allow_public: bool = False,
) -> tuple[str, str]:
    """첫 예약의 보고서를 게시하거나 같은 App이 작성한 기존 리뷰를 찾아 반환한다."""
    marker = f"<!-- pixel-agent-office-review:{execution_id} -->"
    with _open_project(
        project_id,
        write_pull_requests=report is not None,
        expected_repo_id=repo_id,
        expected_installation_id=installation_id,
    ) as (client, repository_path, auth_headers):
        pull_path = f"{repository_path}/pulls/{pull_number}"
        reviews_path = f"{pull_path}/reviews"
        if confirmed_id is not None:
            review_id = confirmed_id
        elif report is not None:
            response = client.get(repository_path, headers=auth_headers)
            response.raise_for_status()
            repository = response.json()
            visibility = repository.get("visibility")
            if repository["id"] != repo_id or (
                visibility != "private" and not (allow_public and visibility == "public")
            ):
                raise GitHubReviewPublicationError("github_publish_visibility")

            response = client.get(pull_path, headers=auth_headers)
            response.raise_for_status()
            pull_request = response.json()
            base = pull_request["base"]
            if (
                base["repo"]["id"] != repo_id or pull_request["state"] != "open"
                or (base["sha"], pull_request["head"]["sha"]) != (base_sha, head_sha)
            ):
                raise GitHubReviewPublicationError("github_publish_pr_changed")

            # 마크다운 서식을 유지하면서 모델이 작성한 멘션과 미디어 삽입 문법을 무력화한다.
            body = re.sub(r"(?<![A-Za-z0-9_])@(?=[A-Za-z0-9])", "＠", report)
            body = body.replace("![", "！[")
            body = re.sub(
                r"<(?=/?(?:img|picture|source|video|audio|iframe|object|embed|svg)\b)",
                "&lt;", body, flags=re.IGNORECASE,
            )
            encoded = body.encode("utf-8")
            if len(encoded) > 60_000:
                body = encoded[:60_000].decode("utf-8", errors="ignore") + "\n\n(게시 분량 제한으로 일부 생략)"
            response = client.post(
                reviews_path,
                headers=auth_headers,
                json={"body": f"{marker}\n\n{body}", "commit_id": head_sha, "event": "COMMENT"},
            )
            response.raise_for_status()
            review_id = str(GitHubResourceId.model_validate(response.json()).id)
        else:
            response = client.get("/app", headers={"Authorization": f"Bearer {create_app_jwt()}"})
            response.raise_for_status()
            bot_login = f"{response.json()['slug']}[bot]"
            review_id = _find_published_review(client, reviews_path, auth_headers, marker, bot_login, head_sha)

        repo_web_path = repository_path.removeprefix("/repos/")
        return review_id, f"https://github.com/{repo_web_path}/pull/{pull_number}#pullrequestreview-{review_id}"


def _find_published_review(
    client: httpx2.Client,
    reviews_path: str,
    auth_headers: dict[str, str],
    marker: str,
    bot_login: str,
    head_sha: str,
) -> str:
    page = 1
    while True:
        response = client.get(reviews_path, headers=auth_headers, params={"per_page": 100, "page": page})
        response.raise_for_status()
        for review in response.json():
            user = review.get("user") or {}
            if (
                user.get("login") == bot_login and user.get("type") == "Bot"
                and review.get("state") == "COMMENTED" and review.get("commit_id") == head_sha
                and (review.get("body") or "").startswith(f"{marker}\n\n")
            ):
                return str(GitHubResourceId.model_validate(review).id)
        if "next" not in response.links:
            raise GitHubReviewPublicationError("github_publish_unconfirmed")
        page += 1
