"""루프백 Agent Server의 읽기 전용 샘플 호출과 응답 검증 모듈"""

from dataclasses import dataclass

from app.modules.runtimes.runner_transport import LoopbackRunner, RunnerRequestError as FixtureRunnerError


FIXTURE_PROFILE = "fixture-read"
FIXTURE_PORT = 8080
FIXTURE_TIMEOUT_SECONDS = 5
FIXTURE_REQUEST = {
    "runtime_profile": FIXTURE_PROFILE,
    "workspace_id": "poc-fixture",
    "permission_profile": "read-only",
}


@dataclass(frozen=True)
class FixtureRunnerClient(LoopbackRunner):
    """테스트 네임스페이스의 고정 샘플 호출 전용 접속 설정"""

    port: int = FIXTURE_PORT

    def read_fixture(self) -> str:
        """작업 ID·Lease·프롬프트 없이 고정 샘플 요청 한 번의 요약만 반환"""
        record = self.post("/internal/runs", FIXTURE_REQUEST, timeout=FIXTURE_TIMEOUT_SECONDS)
        if not isinstance(record, dict) or record.get("status") != "completed":
            raise FixtureRunnerError("invalid_response")
        summary = record.get("summary")
        # JSON에서 복원된 단독 surrogate와 텍스트 줄바꿈 외 제어 문자는 저장 전에 차단
        if not isinstance(summary, str) or not summary.strip() or not summary.replace("\n", "").isprintable():
            raise FixtureRunnerError("invalid_response")
        return summary
