"""운영 호스트 전용 Preview 제어 채널과 상태 보고 API"""

from hmac import compare_digest
from os import getenv
from re import fullmatch
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Response

from app.core import database
from app.modules.previews.lifecycle import PreviewConflict, PreviewJob, PreviewReport, PreviewRun, claim_job, report_run


def manager_token() -> str | None:
    """Preview 전용 토큰이 명시적으로 구성된 경우에만 제어 채널 활성화"""
    token = getenv("PREVIEW_MANAGER_TOKEN", "")
    return token if fullmatch(r"[A-Za-z0-9_-]{32,128}", token) else None


def require_manager(authorization: Annotated[str | None, Header()] = None) -> None:
    """일반 관리자 쿠키와 분리된 호스트 전용 Bearer 인증"""
    token = manager_token()
    if token is None or not authorization or not authorization.isascii() or not compare_digest(authorization, f"Bearer {token}"):
        raise HTTPException(status_code=401, detail="Preview Manager 인증이 필요합니다.")


preview_manager_router = APIRouter(prefix="/api/internal/preview", dependencies=[Depends(require_manager)])


@preview_manager_router.post("/claim", summary="Preview 호스트 작업 점유 및 재개")
def claim_preview_job(response: Response) -> PreviewJob | None:
    """운영 DB를 직접 공유하지 않고 현재 실행과 고정 빌드 입력 전달"""
    response.headers["Cache-Control"] = "no-store"
    with database.engine.begin() as connection:
        return claim_job(connection)


@preview_manager_router.post("/report", summary="Preview 호스트 실행 상태 보고")
def report_preview_job(report: PreviewReport, response: Response) -> PreviewRun:
    """같은 실행을 대상으로 하는 빌드·health·정리 상태만 저장"""
    response.headers["Cache-Control"] = "no-store"
    with database.engine.begin() as connection:
        try:
            return report_run(connection, report)
        except LookupError:
            raise HTTPException(status_code=404, detail="Preview 실행을 찾을 수 없습니다.") from None
        except PreviewConflict:
            raise HTTPException(status_code=409, detail="현재 Preview 실행 상태 또는 승인 정보와 일치하지 않습니다.") from None
