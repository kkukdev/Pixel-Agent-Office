"""GitHub PR 리뷰 마크다운 이스케이프, 멱등 게시 및 기존 리뷰 복구 조회 모듈"""

import re

import httpx2

from app.infrastructure.github import github_client


MAX_REVIEW_BODY_BYTES = 60_000


class GitHubReviewPublicationError(RuntimeError):
    """GitHub PR 리뷰 게시·복구 단계에서 오류 코드를 전달하는 예외"""

    def __init__(self, code: str) -> None:
        """오류 코드를 포함한 예외 초기화

        Args:
            code: 내부 게시 오류 코드(예: `github_publish_pr_changed`)
        """
        super().__init__(code)
        self.code = code


def sanitize_review_markdown(report: str) -> str:
    """마크다운 서식 유지 상태에서 멘션·미디어 문법 무력화 및 60KB 길이 제한 적용

    Args:
        report: LLM이 생성한 원본 리뷰 마크다운 문자열

    Returns:
        GitHub PR 댓글 게시에 안전하게 정제된 본문 문자열
    """
    # GitHub 사용자 멘션 알림 트리거 방지 및 마크다운 이미지·HTML 미디어 태그 무력화
    body = re.sub(r"(?<![A-Za-z0-9_])@(?=[A-Za-z0-9])", "＠", report)
    body = body.replace("![", "！[")
    body = re.sub(
        r"<(?=/?(?:img|picture|source|video|audio|iframe|object|embed|svg)\b)",
        "&lt;",
        body,
        flags=re.IGNORECASE,
    )
    encoded = body.encode("utf-8")
    if len(encoded) > MAX_REVIEW_BODY_BYTES:
        body = encoded[:MAX_REVIEW_BODY_BYTES].decode("utf-8", errors="ignore") + "\n\n(게시 분량 제한으로 일부 생략)"
    return body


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
    """신규 PR 리뷰 게시 또는 중단된 멱등 예약의 기존 GitHub 리뷰 조회·복구

    Args:
        project_id: 대상 오피스 프로젝트 ID
        pull_number: 대상 PR 번호
        repo_id: 기대 저장소 ID
        installation_id: 기대 App 설치 ID
        base_sha: 리뷰 생성 시점의 base 커밋 SHA
        head_sha: 리뷰 생성 시점의 head 커밋 SHA
        execution_id: 중복 게시 판별용 외부 실행 예약 ID
        report: 신규 게시할 리뷰 본문(`None`이면 기존 리뷰 조회 모드)
        confirmed_id: 이미 확정 저장된 GitHub 리뷰 ID
        allow_public: 공개 저장소 게시 허용 여부(수동 게시에서만 `True`)

    Returns:
        `(review_id, review_html_url)` 튜플

    Raises:
        GitHubReviewPublicationError: 공개 범위 불일치, PR 상태·커밋 변경,
            기존 리뷰 미발견 시 발생
    """
    marker = f"<!-- pixel-agent-office-review:{execution_id} -->"
    with github_client._open_project(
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
            # 자동 게시는 private 저장소만 허용하고 수동 게시만 명시적 public 추가 허용
            if repository["id"] != repo_id or (
                visibility != "private" and not (allow_public and visibility == "public")
            ):
                raise GitHubReviewPublicationError("github_publish_visibility")

            response = client.get(pull_path, headers=auth_headers)
            response.raise_for_status()
            pull_request = response.json()
            base = pull_request["base"]
            # 리뷰 작성 이후 PR이 닫혔거나 커밋이 달라진 경우 오래된 리뷰 게시 차단
            if (
                base["repo"]["id"] != repo_id or pull_request["state"] != "open"
                or (base["sha"], pull_request["head"]["sha"]) != (base_sha, head_sha)
            ):
                raise GitHubReviewPublicationError("github_publish_pr_changed")

            body = sanitize_review_markdown(report)
            response = client.post(
                reviews_path,
                headers=auth_headers,
                json={"body": f"{marker}\n\n{body}", "commit_id": head_sha, "event": "COMMENT"},
            )
            response.raise_for_status()
            review_id = str(github_client.GitHubResourceId.model_validate(response.json()).id)
        else:
            # 전송 후 결과 불확실 상태 복구를 위해 현재 App 봇 계정명으로 기존 리뷰 검색
            response = client.get("/app", headers={"Authorization": f"Bearer {github_client.create_app_jwt()}"})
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
    """PR 리뷰 목록을 페이지 순회하며 동일 봇·커밋·실행 마커를 가진 기존 리뷰 ID 탐색

    Args:
        client: GitHub REST API 클라이언트
        reviews_path: `/repos/{owner}/{repo}/pulls/{number}/reviews` 경로
        auth_headers: 설치 토큰 인증 헤더
        marker: 실행 예약 ID가 포함된 HTML 주석 마커
        bot_login: 현재 GitHub App 봇 로그인명
        head_sha: 기대 HEAD 커밋 SHA

    Returns:
        발견된 기존 GitHub 리뷰 ID 문자열

    Raises:
        GitHubReviewPublicationError: 전체 페이지에서 일치 리뷰를 찾지 못할 때 발생
    """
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
                return str(github_client.GitHubResourceId.model_validate(review).id)
        if "next" not in response.links:
            raise GitHubReviewPublicationError("github_publish_unconfirmed")
        page += 1
