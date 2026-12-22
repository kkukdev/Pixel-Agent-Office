"""PR 리뷰 게시 정책·외부 실행 예약 및 결과 재조정 유스케이스"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

import httpx2
from sqlalchemy.engine import RowMapping

from app.core.operational_log import log_event, trace_external_request
from app.infrastructure.github.github_review_publisher import GitHubReviewPublicationError, sync_pull_request_review
from app.modules.permissions.tool_permissions import ReviewToolPermissionError, require_review_tool_permission
from app.modules.projects.repository_settings import AllowedRepository, ReviewPublishMode
from app.modules.reviews.external_execution_repository import (
    ExternalExecution,
    confirm_external_execution,
    discard_unsubmitted_external_execution,
    reserve_external_execution,
    reserve_manual_external_execution,
)
from app.modules.reviews.review_publication_repository import (
    extract_report_commit_shas,
    prepare_review_publication,
    read_manual_publication_target,
    save_manual_review_publication_result,
    save_review_publication_commits,
)
from app.modules.reviews.review_task_repository import ClaimedReviewTask


ManualPublicationRejection = Literal[
    "missing_task", "incomplete", "already_published", "repository_forbidden",
    "installation_changed", "commits_missing", "reservation_unavailable",
]


class ManualPublicationRejected(ValueError):
    """GitHub 호출 전 수동 게시 조건 검증 실패"""

    def __init__(self, reason: ManualPublicationRejection, message: str) -> None:
        """라우터의 오류 매핑용 거절 사유 및 응답 문구 보관"""
        super().__init__(message)
        self.reason = reason


class ManualPublicationFailed(GitHubReviewPublicationError):
    """외부 게시 실패와 운영 이벤트에 필요한 프로젝트·PR 식별자 전달"""

    def __init__(self, code: str, project_id: str, pull_number: int) -> None:
        """오류 코드 및 수동 게시 대상 식별자 보관"""
        super().__init__(code)
        self.project_id = project_id
        self.pull_number = pull_number


@dataclass(frozen=True)
class AutomaticPublicationOutcome:
    """작업 최종 상태 저장에 필요한 내부 보고서·게시 결과"""

    result_markdown: str | None
    error_code: str | None = None
    github_url: str | None = None
    publication_error: str | None = None


def publish_review_report(
    *,
    task_id: str,
    project_id: str,
    pull_number: int,
    target_repo_id: int,
    installation_id: int,
    base_sha: str,
    head_sha: str,
    report_markdown: str,
    execution: ExternalExecution,
    allow_public: bool = False,
) -> str:
    """예약된 외부 실행 토큰으로 GitHub PR 리뷰 게시 또는 기존 게시 결과 복구

    Raises:
        GitHubReviewPublicationError: 권한 부족, PR 변경, 공개 범위 위반, 미확정·통신 오류 시 발생
    """
    def sync(*, body: str | None = None) -> tuple[str, str]:
        """외부 요청 추적과 함께 GitHub 리뷰 생성 또는 기존 게시 조회 호출"""
        operation = "publish_pull_request_review" if body is not None else "lookup_published_review"
        with trace_external_request(task_id, "github", operation):
            return sync_pull_request_review(
                project_id,
                pull_number,
                repo_id=target_repo_id,
                installation_id=installation_id,
                base_sha=base_sha,
                head_sha=head_sha,
                execution_id=execution.execution_id,
                report=body,
                confirmed_id=execution.external_id,
                allow_public=allow_public,
            )

    def reconcile() -> tuple[str, str]:
        """전송 결과가 불확실한 경우 기존 리뷰 조회로 실제 게시 여부 확인"""
        try:
            return sync()
        except (httpx2.HTTPError, OSError, ValueError, KeyError) as error:
            http_status = error.response.status_code if isinstance(error, httpx2.HTTPStatusError) else None
            log_event(
                "review_publication_reconcile_failed",
                task_id=task_id,
                project_id=project_id,
                pull_number=pull_number,
                service="github",
                operation="reconcile_published_review",
                publication_error="github_publish_unconfirmed",
                error_type=type(error).__name__,
                http_status=http_status,
            )
            raise GitHubReviewPublicationError("github_publish_unconfirmed") from error

    try:
        if execution.state == "reserved":
            try:
                external_id, url = sync(body=report_markdown)
            except httpx2.HTTPStatusError as error:
                # 4xx 응답은 서버 거부 확정으로 미확정 예약 폐기, 5xx는 실제 생성 여부 재조회
                if error.response.status_code < 500:
                    discard_unsubmitted_external_execution(
                        execution.execution_id, target_repo_id=target_repo_id
                    )
                    raise
                external_id, url = reconcile()
            except (httpx2.TransportError, ValueError, KeyError):
                external_id, url = reconcile()
        elif execution.state == "needs_check":
            external_id, url = reconcile()
        else:
            external_id, url = sync()
    except GitHubReviewPublicationError as error:
        # POST 전송 전 사전 검사 실패 시 미확정 예약 정리
        if execution.state == "reserved" and error.code in {
            "github_publish_visibility",
            "github_publish_pr_changed",
        }:
            discard_unsubmitted_external_execution(
                execution.execution_id, target_repo_id=target_repo_id
            )
        raise
    except httpx2.HTTPStatusError as error:
        status = error.response.status_code
        denied = status in {401, 403} or (status == 422 and error.request.url.path.endswith("/access_tokens"))
        code = "github_publish_permission_denied" if denied else "github_publish_failed"
        log_event(
            "review_publication_failed",
            task_id=task_id,
            project_id=project_id,
            pull_number=pull_number,
            service="github",
            operation="publish_pull_request_review",
            publication_error=code,
            error_type=type(error).__name__,
            http_status=status,
        )
        raise GitHubReviewPublicationError(code) from error
    except (httpx2.HTTPError, OSError, RuntimeError, ValueError, KeyError) as error:
        log_event(
            "review_publication_failed",
            task_id=task_id,
            project_id=project_id,
            pull_number=pull_number,
            service="github",
            operation="publish_pull_request_review",
            publication_error="github_publish_failed",
            error_type=type(error).__name__,
        )
        raise GitHubReviewPublicationError("github_publish_failed") from error

    if not confirm_external_execution(execution.execution_id, target_repo_id=target_repo_id, external_id=external_id):
        log_event(
            "review_publication_confirm_failed",
            task_id=task_id,
            project_id=project_id,
            pull_number=pull_number,
            service="github",
            operation="confirm_external_execution",
            publication_error="github_publish_unconfirmed",
            status=execution.state,
        )
        raise GitHubReviewPublicationError("github_publish_unconfirmed")
    return url


def _publish_claimed_review(
    task: ClaimedReviewTask, repository: AllowedRepository, *,
    base_sha: str, head_sha: str, report_markdown: str,
) -> str:
    """외부 실행 멱등 예약을 거쳐 비공개 PR 리뷰 게시 또는 기존 게시 결과 복구"""
    action = "github.publish_pull_request_review"
    try:
        require_review_tool_permission(
            action, permission_mode=task.permission_mode,
            target_repo_id=task.target_repo_id, requested_repo_id=repository.repo_id,
        )
    except ReviewToolPermissionError as error:
        raise GitHubReviewPublicationError("github_publish_permission_denied") from error

    execution = reserve_external_execution(
        task.task_id, target_repo_id=task.target_repo_id, lease_token=task.lease_token,
        action=action, operation_key=task.task_id,
    )
    return publish_review_report(
        task_id=task.task_id,
        project_id=repository.project_id,
        pull_number=task.pull_number,
        target_repo_id=task.target_repo_id,
        installation_id=repository.installation_id,
        base_sha=base_sha,
        head_sha=head_sha,
        report_markdown=report_markdown,
        execution=execution,
        allow_public=False,
    )


def resolve_automatic_publication(
    task: ClaimedReviewTask,
    repository: AllowedRepository,
    *,
    mode: ReviewPublishMode,
    was_prepared: bool,
    base_sha: str,
    head_sha: str,
    report_markdown: str,
) -> AutomaticPublicationOutcome:
    """자동 게시 정책 적용 및 게시 실패 시 내부 보고서 보존 여부 판단"""
    if mode == "internal":
        if not was_prepared:
            save_review_publication_commits(task, base_sha=base_sha, head_sha=head_sha)
        return AutomaticPublicationOutcome(report_markdown)

    # 복구 시 준비된 보고서와 SHA를 재사용해 결과와 외부 실행 예약의 정합성 유지
    if not was_prepared:
        prepare_review_publication(task, base_sha=base_sha, head_sha=head_sha, report=report_markdown)
    try:
        github_url = _publish_claimed_review(
            task, repository, base_sha=base_sha, head_sha=head_sha, report_markdown=report_markdown,
        )
    except GitHubReviewPublicationError as error:
        if mode == "github":
            return AutomaticPublicationOutcome(None, error_code=error.code, publication_error=error.code)
        return AutomaticPublicationOutcome(report_markdown, publication_error=error.code)

    result = "GitHub에 PR 리뷰를 게시했습니다." if mode == "github" else report_markdown
    return AutomaticPublicationOutcome(result, github_url=github_url)


def publish_manual_review(task_id: str, repositories: Mapping[str, AllowedRepository]) -> RowMapping:
    """접근 가능한 완료 리뷰를 확인하고 예약·게시·결과 저장 순서로 실행"""
    target = read_manual_publication_target(task_id)
    if target is None or target.pull_number is None:
        raise ManualPublicationRejected("missing_task", "게시할 PR 리뷰 작업을 찾을 수 없습니다.")
    if target.status != "completed" or not target.result_markdown:
        raise ManualPublicationRejected("incomplete", "완료된 PR 리뷰 보고서만 GitHub에 게시할 수 있습니다.")
    if target.github_url is not None:
        raise ManualPublicationRejected("already_published", "이미 GitHub PR에 게시된 리뷰입니다.")

    repository = next(
        (repo for repo in repositories.values() if repo.repo_id == target.target_repo_id),
        None,
    )
    if repository is None:
        raise ManualPublicationRejected("repository_forbidden", "이 저장소에 리뷰를 게시할 권한이 없습니다.")
    if target.installation_id is not None and target.installation_id != repository.installation_id:
        raise ManualPublicationRejected("installation_changed", "리뷰에 저장된 App 설치가 현재 프로젝트 설정과 일치하지 않습니다.")

    # 마이그레이션 이전 보고서는 DB에 커밋 SHA가 없어 본문 메타데이터에서 추출
    if target.base_sha and target.head_sha:
        base_sha, head_sha = target.base_sha, target.head_sha
    else:
        extracted = extract_report_commit_shas(target.result_markdown)
        if extracted is None:
            raise ManualPublicationRejected("commits_missing", "리뷰 대상 커밋 정보를 확인할 수 없어 GitHub에 게시할 수 없습니다.")
        base_sha, head_sha = extracted

    execution = reserve_manual_external_execution(
        task_id,
        target_repo_id=repository.repo_id,
        action="github.publish_pull_request_review",
        operation_key=task_id,
    )
    if execution is None:
        raise ManualPublicationRejected("reservation_unavailable", "현재 PR 리뷰를 게시할 수 없는 상태입니다.")

    publication_mode = target.mode or repository.review_publish_mode
    try:
        github_url = publish_review_report(
            task_id=task_id,
            project_id=repository.project_id,
            pull_number=target.pull_number,
            target_repo_id=repository.repo_id,
            installation_id=repository.installation_id,
            base_sha=base_sha,
            head_sha=head_sha,
            report_markdown=target.result_markdown,
            execution=execution,
            allow_public=True,
        )
    except GitHubReviewPublicationError as error:
        save_manual_review_publication_result(
            task_id,
            mode=publication_mode,
            installation_id=repository.installation_id,
            base_sha=base_sha,
            head_sha=head_sha,
            error_code=error.code,
        )
        raise ManualPublicationFailed(error.code, repository.project_id, target.pull_number) from error

    saved = save_manual_review_publication_result(
        task_id,
        mode=publication_mode,
        installation_id=repository.installation_id,
        base_sha=base_sha,
        head_sha=head_sha,
        github_url=github_url,
    )
    log_event(
        "manual_review_published",
        task_id=task_id,
        project_id=repository.project_id,
        pull_number=target.pull_number,
        service="github",
        operation="manual_publish",
        status=saved["mode"],
    )
    return saved
