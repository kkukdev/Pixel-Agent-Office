from dataclasses import dataclass

import httpx2
from pydantic import BaseModel, Field, TypeAdapter

from app.integrations import github_app
from app.projects.repository_settings import AllowedRepository


class PullRequestSummary(BaseModel):
    number: int
    title: str


_pull_request_list = TypeAdapter(list[PullRequestSummary])


@dataclass(frozen=True)
class PullRequestDiff:
    base_sha: str
    head_sha: str
    diff: str


class PullRequestHeadChangedError(RuntimeError):
    """자동 리뷰가 등록된 HEAD와 GitHub의 현재 HEAD가 다르다."""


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


def list_open_pull_requests(repository: AllowedRepository) -> list[PullRequestSummary]:
    """
    허용된 프로젝트의 열린 PR 번호와 제목을 조회
    """
    with github_app._github_client() as client:
        repository_path, auth_headers = github_app._get_repository_access(client, repository)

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
    with github_app._github_client() as client:
        repository_path, auth_headers = github_app._get_repository_access(client, repository)
        response = client.get(
            f"{repository_path}/pulls/{pull_number}",
            headers=auth_headers,
        )

        if response.status_code == 404:
            return False

        response.raise_for_status()

        return True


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

    with github_app._open_project(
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
            headers={**auth_headers, "Accept": "application/vnd.github.diff"},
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
            diff=response.text,
        )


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

    with github_app._open_project(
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
