"""로그인한 프로젝트 사용자의 QA 자료 승인과 검토 결정 처리"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import ValidationError

from app.infrastructure.llm.llm import LLMProviderError
from app.modules.agents.agent_settings import AgentSettingsError
from app.modules.auth.github_auth import GitHubSession, require_github_session
from app.modules.orchestration.snapshot_qa_repository import SnapshotQaStatus
from app.modules.orchestration.snapshot_qa_service import (
    QaWorkflowConflict, SnapshotQaDecision, SnapshotQaSubmission, decide_snapshot_review, submit_snapshot_review,
)
from app.modules.projects.projects_router import get_reviewable_repositories
from app.modules.runtimes.runtime_profiles import RuntimeProfileError


snapshot_qa_router = APIRouter()
_MAX_SUBMISSION_BYTES = 256 * 1024


def _qa_http_error(error: Exception) -> HTTPException:
    """자료 원문이나 공급자 응답을 노출하지 않는 QA 요청 오류 변환"""
    if isinstance(error, QaWorkflowConflict):
        return HTTPException(status_code=409, detail=str(error))
    if isinstance(error, LookupError):
        return HTTPException(status_code=404, detail="접근 가능한 스냅샷 QA 계획을 찾을 수 없습니다.")
    if isinstance(error, AgentSettingsError):
        return HTTPException(status_code=503, detail="QA 계획의 역할 설정을 확인해 주세요.")
    return HTTPException(status_code=422, detail="승인된 스냅샷, 검토 자료 및 프로젝트 런타임 설정을 확인해 주세요.")


@snapshot_qa_router.post("/{task_id}/snapshot-qa/evidence", status_code=202, summary="스냅샷 QA 자료 전송 승인")
async def submit_qa_evidence(
    task_id: UUID, request: Request, session: Annotated[GitHubSession, Depends(require_github_session)],
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> SnapshotQaStatus:
    """명시 승인한 동일 스냅샷의 diff·테스트 자료를 검토 큐에 등록"""
    if action != "snapshot-qa-submit":
        raise HTTPException(status_code=403, detail="QA 자료 전송 승인을 확인할 수 없습니다.")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > _MAX_SUBMISSION_BYTES:
            raise HTTPException(status_code=413, detail="QA 자료 제출 크기 한도를 초과했습니다.")
        body.extend(chunk)
    try:
        # 기본 본문 검증 오류에 자료 원문이 포함되지 않도록 응답 메시지를 직접 정규화
        submission = SnapshotQaSubmission.model_validate_json(body)
        repositories = await run_in_threadpool(get_reviewable_repositories, session)
        return await run_in_threadpool(submit_snapshot_review, str(task_id), submission, repositories=repositories)
    except (ValidationError, QaWorkflowConflict, LookupError, AgentSettingsError, RuntimeProfileError, LLMProviderError) as error:
        raise _qa_http_error(error) from None


@snapshot_qa_router.post("/{task_id}/snapshot-qa/decision", summary="QA 판정 확인 및 재작업·채택 결정")
def decide_qa_result(
    task_id: UUID, decision: SnapshotQaDecision,
    session: Annotated[GitHubSession, Depends(require_github_session)],
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> SnapshotQaStatus:
    """검토를 승인 또는 거절하고 현재 단계에 따른 후속 상태 확정"""
    if action != "snapshot-qa-decide":
        raise HTTPException(status_code=403, detail="QA 결정 요청을 확인할 수 없습니다.")
    try:
        return decide_snapshot_review(str(task_id), decision, repositories=get_reviewable_repositories(session))
    except (QaWorkflowConflict, LookupError, AgentSettingsError, RuntimeProfileError) as error:
        raise _qa_http_error(error) from None
