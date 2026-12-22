"""GitHub PR 목록, 존재 여부, 원본 diff 및 변경 파일 목록 조회 모듈"""

from dataclasses import dataclass

import httpx2
from pydantic import BaseModel, Field, TypeAdapter

from app.infrastructure.github import github_client
from app.modules.projects.repository_settings import AllowedRepository


class PullRequestSummary(BaseModel):
    """열린 PR 번호와 제목 요약 모델"""

    number: int
    title: str


_pull_request_list = TypeAdapter(list[PullRequestSummary])


@dataclass(frozen=True)
class PullRequestDiff:
    """커밋 SHA 일관성 검증을 마친 PR 통합 diff 모델"""

    base_sha: str
    head_sha: str
    diff: str


class PullRequestHeadChangedError(RuntimeError):
    """등록 시점의 기대 HEAD SHA와 GitHub 현재 HEAD SHA 불일치 예외"""


class PullRequestFile(BaseModel):
    """GitHub PR 개별 변경 파일 메타데이터 및 패치 모델"""

    filename: str
    previous_filename: str | None = None
    status: str
    additions: int = Field(ge=0)
    deletions: int = Field(ge=0)
    patch: str | None = None


_pull_request_files = TypeAdapter(list[PullRequestFile])


@dataclass(frozen=True)
class PullRequestFiles:
    """커밋 SHA 일관성 검증을 마친 PR 변경 파일 전체 목록 모델"""

    base_sha: str
    head_sha: str
    files: tuple[PullRequestFile, ...]


def list_open_pull_requests(repository: AllowedRepository) -> list[PullRequestSummary]:
    """허용 저장소의 열린 PR 최대 20건 번호·제목 조회

    Args:
        repository: 대상 허용 저장소 설정

    Returns:
        열린 `PullRequestSummary` 목록
    """
    with github_client._github_client() as client:
        repository_path, auth_headers = github_client._get_repository_access(client, repository)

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
    """허용 저장소에서 지정 번호 PR 접근 가능 여부 확인

    Args:
        repository: 대상 허용 저장소 설정
        pull_number: 확인할 PR 번호

    Returns:
        PR 존재 여부(`404`일 때 `False`)
    """
    with github_client._github_client() as client:
        repository_path, auth_headers = github_client._get_repository_access(client, repository)
        response = client.get(
            f"{repository_path}/pulls/{pull_number}",
            headers=auth_headers,
        )

        if response.status_code == 404:
            return False

        response.raise_for_status()

        return True


def _check_expected_head(head_sha: str, expected_head_sha: str | None) -> None:
    """웹훅 등록 시점의 기대 HEAD SHA와 현재 HEAD SHA 일치 확인

    Args:
        head_sha: GitHub에서 조회한 현재 HEAD 커밋 SHA
        expected_head_sha: 자동 리뷰 등록 시 기록된 기대 HEAD SHA

    Raises:
        PullRequestHeadChangedError: 기대 HEAD SHA가 지정되었고 불일치할 때 발생
    """
    if expected_head_sha is not None and head_sha != expected_head_sha:
        raise PullRequestHeadChangedError("자동 리뷰 등록 이후 PR HEAD가 변경됐습니다.")


def _get_pull_request_shas(
    client: httpx2.Client,
    pull_path: str,
    auth_headers: dict[str, str],
) -> tuple[str, str]:
    """PR 상세 응답에서 `(base_sha, head_sha)` 추출

    Args:
        client: GitHub REST API 클라이언트
        pull_path: `/repos/{owner}/{repo}/pulls/{number}` 경로
        auth_headers: 설치 토큰 인증 헤더

    Returns:
        `(base_sha, head_sha)` 튜플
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
    """조회 전후 커밋 SHA 불변성을 검증하며 PR 통합 diff 조회

    Args:
        project_id: 대상 오피스 프로젝트 ID
        pull_number: 조회할 PR 번호(1 이상)
        expected_repo_id: 기대 저장소 ID
        expected_installation_id: 기대 App 설치 ID
        expected_head_sha: 기대 HEAD 커밋 SHA

    Returns:
        `base_sha`, `head_sha`, `diff`를 포함한 `PullRequestDiff`

    Raises:
        ValueError: PR 번호가 1 미만인 경우 발생
        PullRequestHeadChangedError: 기대 HEAD SHA와 불일치할 때 발생
        RuntimeError: diff 조회 도중 PR 커밋이 변경된 경우 발생
    """
    if pull_number < 1:
        raise ValueError("PR 번호는 1 이상이어야 합니다.")

    with github_client._open_project(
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

        # diff 수신 중 force-push 또는 새 커밋 푸시 여부 재검증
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
    """대용량 PR의 전체 변경 파일 패치 페이지 순회 조회 및 커밋 일관성 검증

    Args:
        project_id: 대상 오피스 프로젝트 ID
        pull_number: 조회할 PR 번호(1 이상)
        expected_repo_id: 기대 저장소 ID
        expected_installation_id: 기대 App 설치 ID
        expected_head_sha: 기대 HEAD 커밋 SHA

    Returns:
        커밋 SHA와 전체 `PullRequestFile` 튜플을 담은 `PullRequestFiles`

    Raises:
        ValueError: PR 번호가 1 미만인 경우 발생
        PullRequestHeadChangedError: 기대 HEAD SHA와 불일치할 때 발생
        RuntimeError: GitHub 3,000파일 한도 초과, 조회 중 커밋 변경, 파일 누락 시 발생
    """
    if pull_number < 1:
        raise ValueError("PR 번호는 1 이상이어야 합니다.")

    with github_client._open_project(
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

        # GitHub REST API는 단일 PR당 최대 3,000개 변경 파일까지만 반환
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

        # 페이지 순회 중 중복·누락 없이 전체 변경 파일이 수집됐는지 확인
        if len(files) != changed_files or len({file.filename for file in files}) != changed_files:
            raise RuntimeError("GitHub에서 PR 변경 파일 전체를 조회하지 못했습니다.")

        return PullRequestFiles(base_sha, head_sha, tuple(files))
