"""구독·API 실행 경로와 분리된 봉인 작업공간 단건 검증 클라이언트"""

from os import getenv
from time import time

from pydantic import ValidationError

from app.modules.runtimes.contracts import RunnerAttemptStatus, RuntimeAttempt, RuntimeRequest, RuntimeResult
from app.modules.runtimes.runner_transport import LoopbackRunner, RunnerRequestError


WORKSPACE_CHECK_INSTRUCTION = "poc:workspace-read"
WORKSPACE_CHECK_SECONDS = 10


class WorkspaceRunnerClient(LoopbackRunner):
    """고정 루프백 검증기에 작업별 읽기 범위만 전달"""

    def attempt_status(self, attempt: RuntimeAttempt, *, timeout: float) -> RunnerAttemptStatus:
        """현재 검증기의 같은 봉인본 처리 결과만 조회"""
        return self.read_attempt_status("/internal/workspace/status", attempt, "fixture", timeout=timeout)

    def execute(self, request: RuntimeRequest) -> RuntimeResult:
        """마감 시각 내 봉인본 읽기 검증 결과 한 건 수신"""
        remaining = request.deadline - time()
        if remaining <= 0:
            raise RunnerRequestError("timeout")
        response = self.post("/internal/workspace/read", request.model_dump(exclude_none=True), timeout=remaining)
        try:
            return RuntimeResult.model_validate(response)
        except ValidationError:
            raise RunnerRequestError("invalid_response") from None


def configured_workspace_runner() -> WorkspaceRunnerClient:
    """구독 실행기와 별도로 운영자가 지정한 검증기 환경 확인"""
    port = getenv("AGENT_SERVER_WORKSPACE_PORT", "")
    token = getenv("AGENT_SERVER_WORKSPACE_TOKEN", "")
    if len(port) <= 5 and port.isascii() and port.isdecimal():
        try:
            return WorkspaceRunnerClient(port=int(port), token=token)
        except ValueError:
            pass
    raise RunnerRequestError("configuration")
