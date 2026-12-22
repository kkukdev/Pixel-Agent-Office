"""GitHub 웹훅 HMAC-SHA256 서명 검증 및 자동 PR 리뷰 수신 라우터 모듈"""

import hmac
import os
import re
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from ruamel.yaml.error import YAMLError

from app.core.operational_log import log_event
from app.modules.projects.repository_settings import load_allowed_repositories
from app.modules.reviews.github_webhook_repository import record_pull_request_delivery


MAX_WEBHOOK_PAYLOAD_BYTES = 25 * 1024 * 1024

github_webhook_router = APIRouter(prefix="/api/webhooks/github", tags=["GitHub Webhook"])


GitHubId = Annotated[int, Field(strict=True, gt=0, le=2**63 - 1)]


class _GitHubResource(BaseModel):
    """웹훅 페이로드 내 GitHub 리소스 ID 모델"""

    id: GitHubId


class _NamedReference(BaseModel):
    """웹훅 페이로드 내 브랜치 참조명 모델"""

    ref: str


class _HeadCommit(BaseModel):
    """웹훅 페이로드 내 40자리 16진수 HEAD 커밋 SHA 모델"""

    sha: str = Field(pattern=r"^[0-9a-f]{40}$")


class _Author(BaseModel):
    """웹훅 페이로드 내 PR 작성자 로그인명 모델"""

    login: str


class _Label(BaseModel):
    """웹훅 페이로드 내 PR 라벨명 모델"""

    name: str


class _PullRequest(BaseModel):
    """웹훅 페이로드 내 PR 상태·브랜치·작성자·라벨 모델"""

    model_config = ConfigDict(strict=True)

    head: _HeadCommit
    base: _NamedReference
    state: str
    draft: bool = False
    user: _Author | None = None
    labels: list[_Label] = Field(default_factory=list)


class _PullRequestDelivery(BaseModel):
    """GitHub `pull_request` 웹훅 이벤트 검증 모델"""

    action: str
    number: GitHubId
    repository: _GitHubResource
    installation: _GitHubResource
    pull_request: _PullRequest


def _register_pull_request_delivery(delivery_id: str, payload: _PullRequestDelivery) -> None:
    """저장소별 자동 리뷰 정책 대조 후 웹훅 수신 이력 기록 및 리뷰 작업 등록

    Args:
        delivery_id: 정규화된 `X-GitHub-Delivery` UUID 문자열
        payload: 검증된 PR 웹훅 이벤트 본문

    Raises:
        HTTPException: 허용 저장소 설정 파일 로드 실패 시 `503`
    """
    try:
        repositories = load_allowed_repositories()
    except (OSError, ValueError, YAMLError):
        raise HTTPException(status_code=503, detail="저장소별 자동 리뷰 설정을 확인해 주세요.") from None

    repository = next((item for item in repositories.values() if item.repo_id == payload.repository.id), None)
    # 미등록 저장소 또는 설치 ID 불일치 이벤트는 오류 없이 무시
    if repository is None or repository.installation_id != payload.installation.id:
        log_event(
            "webhook_ignored",
            service="github",
            operation="pull_request",
            delivery_id=delivery_id,
            pull_number=payload.number,
            status="unregistered_repository",
        )
        return

    policy = repository.auto_review
    pull = payload.pull_request
    authors = {author.casefold() for author in policy.authors}
    required_labels = {label.casefold() for label in policy.required_labels}
    should_review = (
        policy.enabled
        and payload.action in policy.actions
        and pull.state == "open"
        and (policy.include_drafts or not pull.draft)
        and (not policy.base_branches or pull.base.ref in policy.base_branches)
        and (not authors or (pull.user is not None and pull.user.login.casefold() in authors))
        and required_labels <= {label.name.casefold() for label in pull.labels}
    )
    outcome, task_id = record_pull_request_delivery(
        delivery_id=delivery_id,
        repository=repository,
        pull_number=payload.number,
        head_sha=pull.head.sha,
        should_review=should_review,
    )
    log_event(
        "webhook_processed",
        service="github",
        operation="pull_request",
        delivery_id=delivery_id,
        project_id=repository.project_id,
        pull_number=payload.number,
        task_id=task_id,
        status=outcome,
    )


@github_webhook_router.post(
    "",
    status_code=204,
    summary="GitHub 웹훅 수신",
    responses={
        400: {"description": "이벤트 헤더 또는 본문이 올바르지 않음"},
        401: {"description": "웹훅 서명 검증 실패"},
        413: {"description": "요청 본문 크기 초과"},
        501: {"description": "아직 처리할 수 없는 웹훅 이벤트"},
        503: {"description": "웹훅 시크릿 또는 저장소 설정 오류"},
    },
)
async def receive_github_webhook(request: Request) -> Response:
    """원본 바이트 스트림 서명 검증 후 정책 일치 PR을 자동 리뷰 대기열에 등록

    Args:
        request: GitHub 웹훅 헤더와 스트림 본문을 담은 요청 객체

    Returns:
        수신 처리 완료 시 `204 No Content`

    Raises:
        HTTPException: 헤더·본문 형식 오류(`400`), 서명 검증 실패(`401`),
            본문 크기 초과(`413`), 미지원 이벤트(`501`), 시크릿·설정 오류(`503`)
    """
    secret = os.getenv("GITHUB_WEBHOOK_SECRET", "")
    if not secret.strip():
        raise HTTPException(status_code=503, detail="GitHub 웹훅 시크릿을 설정해 주세요.")

    signatures = request.headers.getlist("X-Hub-Signature-256")
    if len(signatures) != 1 or re.fullmatch(r"sha256=[0-9a-f]{64}", signatures[0]) is None:
        log_event(
            "webhook_rejected",
            service="github",
            error_code="invalid_signature_header",
            http_status=401,
        )
        raise HTTPException(status_code=401, detail="GitHub 웹훅 서명을 확인할 수 없습니다.")

    # 파싱 전 수신 바이트 원문 그대로 스트리밍하며 HMAC-SHA256 서명 계산
    signature = hmac.new(secret.encode("utf-8"), digestmod="sha256")
    events = request.headers.getlist("X-GitHub-Event")
    payload = bytearray() if events == ["pull_request"] else None
    payload_size = 0
    async for chunk in request.stream():
        payload_size += len(chunk)
        if payload_size > MAX_WEBHOOK_PAYLOAD_BYTES:
            log_event(
                "webhook_rejected",
                service="github",
                error_code="payload_too_large",
                http_status=413,
            )
            raise HTTPException(status_code=413, detail="GitHub 웹훅 본문이 너무 큽니다.")
        signature.update(chunk)
        if payload is not None:
            payload.extend(chunk)

    expected = f"sha256={signature.hexdigest()}"
    if not hmac.compare_digest(expected, signatures[0]):
        log_event(
            "webhook_rejected",
            service="github",
            error_code="invalid_signature",
            http_status=401,
        )
        raise HTTPException(status_code=401, detail="GitHub 웹훅 서명을 확인할 수 없습니다.")

    if len(events) != 1 or not events[0].strip():
        raise HTTPException(status_code=400, detail="GitHub 이벤트 헤더를 확인할 수 없습니다.")

    if events[0] == "ping":
        log_event("webhook_received", service="github", operation="ping", status="ignored")
        return Response(status_code=204)

    if payload is None:
        log_event(
            "webhook_rejected",
            service="github",
            operation=events[0],
            error_code="unsupported_event",
            http_status=501,
        )
        raise HTTPException(status_code=501, detail="아직 처리할 수 없는 GitHub 웹훅 이벤트입니다.")

    deliveries = request.headers.getlist("X-GitHub-Delivery")
    if len(deliveries) != 1 or re.fullmatch(
        r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}", deliveries[0],
    ) is None:
        raise HTTPException(status_code=400, detail="GitHub 웹훅 전달 ID를 확인할 수 없습니다.")

    try:
        event = _PullRequestDelivery.model_validate_json(payload)
    except ValidationError:
        raise HTTPException(status_code=400, detail="PR 웹훅 본문을 확인할 수 없습니다.") from None

    await run_in_threadpool(_register_pull_request_delivery, str(UUID(deliveries[0])), event)
    return Response(status_code=204)
