import hmac
import os
import re

from fastapi import APIRouter, HTTPException, Request, Response


MAX_WEBHOOK_PAYLOAD_BYTES = 25 * 1024 * 1024

github_webhook_router = APIRouter(prefix="/api/webhooks/github", tags=["GitHub Webhook"])


@github_webhook_router.post(
    "",
    status_code=204,
    summary="GitHub 웹훅 수신",
    responses={
        400: {"description": "이벤트 헤더가 올바르지 않음"},
        401: {"description": "웹훅 서명 검증 실패"},
        413: {"description": "요청 본문 크기 초과"},
        501: {"description": "아직 처리할 수 없는 웹훅 이벤트"},
        503: {"description": "웹훅 시크릿 미설정"},
    },
)
async def receive_github_webhook(request: Request) -> Response:
    """원본 요청 본문의 서명을 검증하고 연결 확인 이벤트에 응답한다."""
    secret = os.getenv("GITHUB_WEBHOOK_SECRET", "")
    if not secret.strip():
        raise HTTPException(status_code=503, detail="GitHub 웹훅 시크릿을 설정해 주세요.")

    signatures = request.headers.getlist("X-Hub-Signature-256")
    if len(signatures) != 1 or re.fullmatch(r"sha256=[0-9a-f]{64}", signatures[0]) is None:
        raise HTTPException(status_code=401, detail="GitHub 웹훅 서명을 확인할 수 없습니다.")

    # 본문을 변환하기 전에 수신한 바이트 그대로 서명을 계산한다.
    signature = hmac.new(secret.encode("utf-8"), digestmod="sha256")
    payload_size = 0
    async for chunk in request.stream():
        payload_size += len(chunk)
        if payload_size > MAX_WEBHOOK_PAYLOAD_BYTES:
            raise HTTPException(status_code=413, detail="GitHub 웹훅 본문이 너무 큽니다.")
        signature.update(chunk)

    expected = f"sha256={signature.hexdigest()}"
    if not hmac.compare_digest(expected, signatures[0]):
        raise HTTPException(status_code=401, detail="GitHub 웹훅 서명을 확인할 수 없습니다.")

    events = request.headers.getlist("X-GitHub-Event")
    if len(events) != 1 or not events[0].strip():
        raise HTTPException(status_code=400, detail="GitHub 이벤트 헤더를 확인할 수 없습니다.")

    if events[0] == "ping":
        return Response(status_code=204)

    raise HTTPException(status_code=501, detail="아직 처리할 수 없는 GitHub 웹훅 이벤트입니다.")
