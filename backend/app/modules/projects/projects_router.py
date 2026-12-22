"""리뷰 대상 프로젝트·열린 PR 조회 및 수동 PR 리뷰 등록 라우터 모듈"""

from typing import Annotated
from uuid import UUID

import httpx2
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from ruamel.yaml.error import YAMLError

from app.modules.auth.github_auth import GitHubSession, require_github_session
from app.infrastructure.github.github_client import list_user_repository_pairs
from app.infrastructure.github.github_pull_requests import (
    PullRequestSummary,
    list_open_pull_requests,
    pull_request_exists,
)
from app.core.operational_log import log_event
from app.modules.projects.repository_settings import AllowedRepository, load_allowed_repositories
from app.modules.research.search_settings import WebSearchMode
from app.modules.tasks.task_repository import create_review_task
from app.modules.permissions.tool_permissions import DEFAULT_PERMISSION_MODE, PermissionMode


projects_router = APIRouter(
    prefix="/api/projects",
)


class ProjectSummary(BaseModel):
    """리뷰 가능한 프로젝트 식별자 요약 모델"""

    project_id: str


class ReviewRequest(BaseModel):
    """수동 PR 리뷰 등록 요청 본문 모델"""

    model_config = ConfigDict(extra="forbid")

    pull_number: int = Field(
        strict=True,
        gt=0,
        le=2**63 - 1,
        description="리뷰할 GitHub PR 번호",
    )
    permission_mode: PermissionMode = Field(
        default=DEFAULT_PERMISSION_MODE,
        description="리뷰 작업에 저장할 권한 모드",
    )
    web_search_mode: WebSearchMode | None = Field(
        default=None,
        description="PR 리뷰 작업 웹 검색 모드(auto/on/off, 생략 시 역할 기본값 적용)",
    )


class ReviewAccepted(BaseModel):
    """접수 완료된 PR 리뷰 작업 ID 응답 모델"""

    task_id: UUID


def get_reviewable_repositories(
    session: Annotated[GitHubSession, Depends(require_github_session)],
) -> dict[str, AllowedRepository]:
    """로그인 사용자가 접근 가능하고 서버 허용 목록에도 등록된 저장소 교집합 조회

    Args:
        session: 인증된 관리자 GitHub 세션

    Returns:
        접근 권한이 확인된 `project_id -> AllowedRepository` 매핑

    Raises:
        HTTPException: GitHub 토큰 만료(`401`), GitHub 권한 조회 실패(`502`),
            저장소 설정 파일 오류(`503`)
    """
    try:
        repositories = load_allowed_repositories()
    except (OSError, ValueError, YAMLError):
        raise HTTPException(status_code=503, detail="등록된 프로젝트 설정을 확인해 주세요.") from None

    try:
        accessible_pairs = list_user_repository_pairs(
            session.access_token,
            {repo.installation_id for repo in repositories.values()},
        )
    except httpx2.HTTPStatusError as exc:
        if exc.response.status_code == 401:
            raise HTTPException(
                status_code=401,
                detail="GitHub 계정을 다시 연결해 주세요.",
            ) from None
        raise HTTPException(
            status_code=502,
            detail="GitHub 저장소 권한을 확인할 수 없습니다.",
        ) from None
    except (httpx2.RequestError, ValueError):
        raise HTTPException(
            status_code=502,
            detail="GitHub 저장소 권한을 확인할 수 없습니다.",
        ) from None

    return {
        project_id: repo
        for project_id, repo in repositories.items()
        if (repo.installation_id, repo.repo_id) in accessible_pairs
    }


ReviewableRepositories = Annotated[
    dict[str, AllowedRepository],
    Depends(get_reviewable_repositories),
]


@projects_router.get("", summary="리뷰 대상 프로젝트 목록 조회")
def read_projects(repositories: ReviewableRepositories) -> list[ProjectSummary]:
    """접근 가능한 허용 프로젝트 ID 목록의 이름순 정렬 반환

    Args:
        repositories: 접근 권한이 검증된 프로젝트 매핑

    Returns:
        이름순으로 정렬된 `ProjectSummary` 목록
    """
    return [
        ProjectSummary(project_id=project_id)
        for project_id in sorted(repositories)
    ]


@projects_router.get(
    "/{project_id}/pulls",
    summary="프로젝트의 열린 PR 목록 조회",
    responses={
        404: {"description": "등록된 프로젝트를 찾을 수 없음"},
        502: {"description": "GitHub에서 PR 목록을 확인할 수 없음"},
    },
)
def read_project_pulls(
    project_id: str,
    repositories: ReviewableRepositories,
) -> list[PullRequestSummary]:
    """지정 프로젝트의 열린 PR 번호와 제목 목록 최대 20건 조회

    Args:
        project_id: 조회할 프로젝트 ID
        repositories: 접근 권한이 검증된 프로젝트 매핑

    Returns:
        열린 `PullRequestSummary` 목록

    Raises:
        HTTPException: 프로젝트 미존재(`404`), GitHub API 조회 실패(`502`)
    """
    repository = repositories.get(project_id)
    if repository is None:
        raise HTTPException(status_code=404, detail="리뷰 가능한 프로젝트를 찾을 수 없습니다.")

    try:
        return list_open_pull_requests(repository)
    except httpx2.HTTPError:
        raise HTTPException(
            status_code=502,
            detail="GitHub에서 PR 목록을 확인할 수 없습니다.",
        ) from None


@projects_router.post(
    "/{project_id}/reviews",
    status_code=202,
    summary="PR 리뷰 요청 등록",
    responses={
        401: {"description": "GitHub 세션이 없거나 유효하지 않음"},
        403: {"description": "관리자 권한이 없음"},
        404: {"description": "프로젝트 또는 PR을 찾을 수 없음"},
        502: {"description": "GitHub에서 PR을 확인할 수 없음"},
        503: {"description": "Access 인증을 처리할 수 없음"},
    },
)
def register_review(
    project_id: str,
    request: ReviewRequest,
    repositories: ReviewableRepositories,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> ReviewAccepted:
    """허용 프로젝트의 PR 존재 확인 후 대기 리뷰 작업 등록

    Args:
        project_id: 리뷰 대상 프로젝트 ID
        request: PR 번호와 권한 모드 요청 본문
        repositories: 접근 권한이 검증된 프로젝트 매핑
        action: CSRF 방어용 `X-Office-Action` 헤더 값

    Returns:
        생성된 작업 ID를 담은 `ReviewAccepted`

    Raises:
        HTTPException: 헤더 불일치(`403`), 프로젝트·PR 미존재(`404`), GitHub 조회 실패(`502`)
    """
    if action != "review-create":
        raise HTTPException(status_code=403, detail="리뷰 등록 요청을 확인할 수 없습니다.")

    repository = repositories.get(project_id)
    if repository is None:
        raise HTTPException(status_code=404, detail="리뷰 가능한 프로젝트를 찾을 수 없습니다.")

    try:
        exists = pull_request_exists(repository, request.pull_number)
    except httpx2.HTTPError as error:
        http_status = error.response.status_code if isinstance(error, httpx2.HTTPStatusError) else None
        log_event(
            "review_registration_failed",
            project_id=project_id,
            pull_number=request.pull_number,
            service="github",
            operation="pull_request_exists",
            error_type=type(error).__name__,
            http_status=http_status,
        )
        raise HTTPException(
            status_code=502,
            detail="GitHub에서 PR을 확인할 수 없습니다.",
        ) from None

    if not exists:
        raise HTTPException(status_code=404, detail="해당 PR을 찾을 수 없습니다.")

    task_id = create_review_task(
        repository.repo_id,
        request.pull_number,
        permission_mode=request.permission_mode,
        web_search_mode=request.web_search_mode,
    )
    log_event(
        "review_task_created",
        task_id=task_id,
        project_id=project_id,
        pull_number=request.pull_number,
        role_id="developer",
        status="queued",
    )

    return ReviewAccepted(task_id=UUID(task_id))
