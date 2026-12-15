import re

import httpx2

from app.integrations import github_app


MAX_REVIEW_BODY_BYTES = 60_000


class GitHubReviewPublicationError(RuntimeError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def sanitize_review_markdown(report: str) -> str:
    """마크다운 서식을 유지하면서 멘션·미디어 삽입 문법을 무력화하고 길이를 제한한다."""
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
    """첫 예약의 보고서를 게시하거나 같은 App이 작성한 기존 리뷰를 찾아 반환한다."""
    marker = f"<!-- pixel-agent-office-review:{execution_id} -->"
    with github_app._open_project(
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

            body = sanitize_review_markdown(report)
            response = client.post(
                reviews_path,
                headers=auth_headers,
                json={"body": f"{marker}\n\n{body}", "commit_id": head_sha, "event": "COMMENT"},
            )
            response.raise_for_status()
            review_id = str(github_app.GitHubResourceId.model_validate(response.json()).id)
        else:
            response = client.get("/app", headers={"Authorization": f"Bearer {github_app.create_app_jwt()}"})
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
                return str(github_app.GitHubResourceId.model_validate(review).id)
        if "next" not in response.links:
            raise GitHubReviewPublicationError("github_publish_unconfirmed")
        page += 1
