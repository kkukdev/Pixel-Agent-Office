"""PR 리뷰 보고서 게시 정책 스냅샷·자동/수동 GitHub 게시·결과 저장 모듈"""

import re
from dataclasses import dataclass

import httpx2
from sqlalchemy import text
from sqlalchemy.engine import RowMapping

from app.core.database import engine
from app.infrastructure.github.github_review_publisher import GitHubReviewPublicationError, sync_pull_request_review
from app.core.operational_log import log_event, trace_external_request
from app.modules.projects.repository_settings import AllowedRepository
from app.modules.reviews.external_execution_repository import (
    ExternalExecution,
    confirm_external_execution,
    discard_unsubmitted_external_execution,
)
from app.modules.tasks.task_history import record_task_status_change
from app.modules.reviews.review_task_repository import ClaimedReviewTask, ReviewLeaseLostError


_REPORT_BASE_SHA_RE = re.compile(r"^- Base:\s*`([0-9a-fA-F]{40})`", re.MULTILINE)
_REPORT_HEAD_SHA_RE = re.compile(r"^- Head:\s*`([0-9a-fA-F]{40})`", re.MULTILINE)


@dataclass(frozen=True)
class ManualReviewPublicationTarget:
    """수동 PR 리뷰 게시 대상 작업 및 커밋 메타데이터 스냅샷"""

    task_id: str
    status: str
    target_repo_id: int
    pull_number: int | None
    result_markdown: str | None
    mode: str | None
    installation_id: int | None
    base_sha: str | None
    head_sha: str | None
    github_url: str | None


def extract_report_commit_shas(result_markdown: str | None) -> tuple[str, str] | None:
    """커밋 컬럼이 비어 있는 기존 리뷰 보고서 본문에서 Base/Head SHA 보조 추출"""
    if not result_markdown:
        return None
    base_match = _REPORT_BASE_SHA_RE.search(result_markdown)
    head_match = _REPORT_HEAD_SHA_RE.search(result_markdown)
    if not base_match or not head_match:
        return None
    return base_match.group(1).lower(), head_match.group(1).lower()


def snapshot_review_publication(task: ClaimedReviewTask, repository: AllowedRepository) -> RowMapping:
    """실행 시작 시점의 게시 모드·설치 ID를 기록하고 복구 재시도 시 동일 스냅샷 반환"""
    with engine.begin() as connection:
        connection.execute(text("""
            INSERT INTO github_review_publications (task_id, mode, installation_id)
            SELECT task_id, :mode, :installation_id FROM tasks
            WHERE task_id = :task_id AND status = 'running' AND lease_token = :lease_token
                AND lease_expires_at > unixepoch()
            ON CONFLICT (task_id) DO NOTHING
        """), {
            "task_id": task.task_id,
            "mode": repository.review_publish_mode,
            "installation_id": repository.installation_id,
            "lease_token": task.lease_token,
        })
        snapshot = connection.execute(text("""
            SELECT publication.mode, publication.installation_id, publication.base_sha,
                publication.head_sha, publication.prepared_markdown
            FROM github_review_publications AS publication
            JOIN tasks ON tasks.task_id = publication.task_id
            WHERE tasks.task_id = :task_id AND tasks.status = 'running' AND tasks.lease_token = :lease_token
                AND tasks.lease_expires_at > unixepoch()
        """), {"task_id": task.task_id, "lease_token": task.lease_token}).mappings().one_or_none()
        if snapshot is None:
            raise ReviewLeaseLostError("리뷰 게시 정책을 저장할 실행 임대가 없습니다.")
        return snapshot


def save_review_publication_commits(task: ClaimedReviewTask, *, base_sha: str, head_sha: str) -> None:
    """내부 전용 리뷰에서도 후속 수동 게시 검증용 base/head 커밋 SHA 보존"""
    with engine.begin() as connection:
        updated = connection.execute(text("""
            UPDATE github_review_publications
            SET base_sha = COALESCE(base_sha, :base_sha),
                head_sha = COALESCE(head_sha, :head_sha)
            WHERE task_id = :task_id AND EXISTS (
                SELECT 1 FROM tasks WHERE task_id = :task_id AND status = 'running'
                    AND lease_token = :lease_token AND lease_expires_at > unixepoch()
            )
            RETURNING task_id
        """), {
            "task_id": task.task_id,
            "base_sha": base_sha,
            "head_sha": head_sha,
            "lease_token": task.lease_token,
        }).scalar_one_or_none()
        if updated is None:
            raise ReviewLeaseLostError("리뷰 커밋 정보를 저장할 실행 임대가 없습니다.")


def prepare_review_publication(task: ClaimedReviewTask, *, base_sha: str, head_sha: str, report: str) -> None:
    """외부 게시 요청 전 보고서 본문과 커밋 SHA를 사전 저장해 중단 시 동일 결과 복구 보장"""
    with engine.begin() as connection:
        prepared = connection.execute(text("""
            UPDATE github_review_publications
            SET base_sha = :base_sha, head_sha = :head_sha, prepared_markdown = :report
            WHERE task_id = :task_id AND prepared_markdown IS NULL AND EXISTS (
                SELECT 1 FROM tasks WHERE task_id = :task_id AND status = 'running'
                    AND lease_token = :lease_token AND lease_expires_at > unixepoch()
            )
            RETURNING task_id
        """), {
            "task_id": task.task_id,
            "base_sha": base_sha,
            "head_sha": head_sha,
            "report": report,
            "lease_token": task.lease_token,
        }).scalar_one_or_none()
        if prepared is None:
            raise ReviewLeaseLostError("리뷰 결과를 게시용으로 저장할 실행 임대가 없습니다.")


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


def read_manual_publication_target(task_id: str) -> ManualReviewPublicationTarget | None:
    """수동 GitHub PR 게시 대상 작업의 상태·보고서·커밋 정보 조회"""
    with engine.connect() as connection:
        row = connection.execute(text("""
            SELECT t.task_id, t.status, t.target_repo_id, t.result_markdown,
                review.pull_number AS pull_number,
                pub.mode AS mode,
                pub.installation_id AS installation_id,
                pub.base_sha AS base_sha,
                pub.head_sha AS head_sha,
                pub.github_url AS github_url
            FROM tasks AS t
            LEFT JOIN github_review_runs AS review ON review.task_id = t.task_id
            LEFT JOIN github_review_publications AS pub ON pub.task_id = t.task_id
            WHERE t.task_id = :task_id
        """), {"task_id": task_id}).mappings().one_or_none()
        if row is None:
            return None
        return ManualReviewPublicationTarget(
            task_id=row["task_id"],
            status=row["status"],
            target_repo_id=row["target_repo_id"],
            pull_number=row["pull_number"],
            result_markdown=row["result_markdown"],
            mode=row["mode"],
            installation_id=row["installation_id"],
            base_sha=row["base_sha"],
            head_sha=row["head_sha"],
            github_url=row["github_url"],
        )


def save_manual_review_publication_result(
    task_id: str,
    *,
    mode: str,
    installation_id: int,
    base_sha: str,
    head_sha: str,
    github_url: str | None = None,
    error_code: str | None = None,
) -> RowMapping:
    """관리자 수동 게시 결과를 `github_review_publications`에 기록하고 성공 시 SSE 이벤트 생성"""
    if (github_url is None) == (error_code is None):
        raise ValueError("게시 URL과 오류 코드 중 하나만 지정해야 합니다.")

    with engine.begin() as connection:
        connection.execute(text("""
            INSERT INTO github_review_publications
                (task_id, mode, installation_id, base_sha, head_sha)
            VALUES (:task_id, :mode, :installation_id, :base_sha, :head_sha)
            ON CONFLICT (task_id) DO NOTHING
        """), {
            "task_id": task_id,
            "mode": mode,
            "installation_id": installation_id,
            "base_sha": base_sha,
            "head_sha": head_sha,
        })
        connection.execute(text("""
            UPDATE github_review_publications
            SET base_sha = COALESCE(base_sha, :base_sha),
                head_sha = COALESCE(head_sha, :head_sha),
                github_url = COALESCE(github_url, :github_url),
                error_code = CASE
                    WHEN github_url IS NOT NULL OR :github_url IS NOT NULL THEN NULL
                    ELSE :error_code
                END
            WHERE task_id = :task_id
        """), {
            "task_id": task_id,
            "base_sha": base_sha,
            "head_sha": head_sha,
            "github_url": github_url,
            "error_code": error_code,
        })
        # 이미 완료된 작업이라도 수동 게시 URL 갱신을 SSE 구독 클라이언트에 통지
        if github_url is not None:
            record_task_status_change(connection, task_id, "completed", "completed")
        return connection.execute(text("""
            SELECT mode, github_url, error_code
            FROM github_review_publications
            WHERE task_id = :task_id
        """), {"task_id": task_id}).mappings().one()
