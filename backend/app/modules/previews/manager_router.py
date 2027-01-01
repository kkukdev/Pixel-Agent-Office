"""운영 호스트 전용 Preview 제어 채널과 상태 보고 API"""

from hmac import compare_digest
from os import getenv
from re import fullmatch
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import Field

from app.core import database
from app.modules.auth.access_auth import verify_access_admin
from app.modules.previews.entry import PreviewGrant, load_preview_entry, matches_current_preview
from app.modules.previews.lifecycle import PreviewConflict, PreviewJob, PreviewReport, PreviewRun, claim_job, read_ready_job, report_run
from app.modules.projects.repository_settings import load_allowed_repositories
from app.modules.runtimes.contracts import ExecutionId, RuntimeContract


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


class PreviewAccessRequest(RuntimeContract):
    """게이트웨이에서 받은 실행 ID와 원래 Preview 호스트"""

    run_id: ExecutionId
    host: Annotated[str, Field(max_length=253)]


@preview_manager_router.post("/access", summary="Preview 전용 Access 인증과 산출물 접근 확인")
def authorize_preview(payload: PreviewAccessRequest, request: Request, response: Response) -> PreviewGrant:
    """오피스 세션 쿠키 없이 매 요청의 Access 인증·실행·현행 승인 검증"""
    entry = load_preview_entry()
    if entry is None or payload.host != entry.host(payload.run_id):
        raise HTTPException(status_code=404, detail="Preview 주소를 확인해 주세요.")
    verify_access_admin(request, entry.access)
    try:
        with database.engine.connect() as connection:
            job = read_ready_job(connection, payload.run_id)
        repository = load_allowed_repositories().get(job.run.project_id)
        if not matches_current_preview(job, repository):
            raise LookupError
    except LookupError:
        raise HTTPException(status_code=404, detail="열 수 있는 Preview가 없습니다.") from None
    except (OSError, ValueError):
        raise HTTPException(status_code=503, detail="Preview 승인 설정을 확인해 주세요.") from None
    response.headers["Cache-Control"] = "no-store"
    return PreviewGrant.model_validate({key: getattr(job.run, key) for key in PreviewGrant.model_fields})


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
