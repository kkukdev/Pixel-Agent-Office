"""기존 GitHub App 모듈의 공개 심볼 및 PR 연동 호환 모듈"""

from importlib import import_module
from typing import TYPE_CHECKING, Any

from app.infrastructure.github.github_client import (
    GitHubResourceId,
    PRIVATE_KEY_PATH,
    UnknownProjectError,
    _get_repository_access as _get_repository_access,
    _github_client as _github_client,
    _open_project as _open_project,
    create_app_jwt,
    list_user_repository_pairs,
)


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
