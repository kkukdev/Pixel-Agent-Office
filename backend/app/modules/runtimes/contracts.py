"""런타임 프로필·권한 및 실행 시도와 이벤트의 내부 계약"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator


ProfileId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]*$", max_length=64)]
ExecutionId = Annotated[str, Field(pattern=r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$")]
SnapshotSha = Annotated[str, Field(pattern=r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")]
RuntimeKind = Literal["api", "codex_cli", "antigravity_cli", "fixture"]
SubscriptionKind = Literal["codex_cli", "antigravity_cli"]
RuntimeCapability = Literal["text", "workspace_read"]
SelectionMode = Literal["legacy", "manual", "automatic"]
TerminalStatus = Literal["completed", "failed", "cancelled", "timed_out"]
RuntimeStatus = Literal["reserved", "running", "completed", "failed", "cancelled", "timed_out"]
EventKind = Literal["reserved", "started", "progress", "completed", "failed", "cancelled", "timed_out"]
QuotaResetAt = Annotated[int, Field(gt=0, le=253402300799, description="공급자가 알려준 구독 한도 갱신 시각(Unix 초)")]
RuntimeErrorCode = Literal[
    "authentication", "configuration", "connection", "execution_failed", "invalid_request", "invalid_response",
    "permission_denied", "rate_limit", "subscription_limit", "timeout", "upstream", "credits_not_blocked",
]


class RuntimeContract(BaseModel):
    """런타임 데이터의 예상하지 못한 필드와 암묵적 타입 변환 방지"""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


AntigravityModelId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]*$", max_length=96)]
AntigravityEffort = Literal["low", "medium", "high", "xhigh"]


class AntigravityOptions(RuntimeContract):
    """CLI에 고정 전달할 모델 식별자와 선택적 추론 강도"""

    model_id: AntigravityModelId
    effort: AntigravityEffort | None = None


class AntigravityModel(RuntimeContract):
    """공급자 기본값 이외에 명시적으로 선택 가능한 추론 강도"""

    model_id: AntigravityModelId
    efforts: Annotated[list[AntigravityEffort], Field(max_length=4)]


class AntigravityModelCatalog(RuntimeContract):
    """실행기에서 정규화한 현재 구독 계정의 모델 목록"""

    models: Annotated[list[AntigravityModel], Field(max_length=100)]

    @model_validator(mode="after")
    def check_unique_models(self) -> "AntigravityModelCatalog":
        """중복 모델이나 강도가 포함된 내부 목록 거절"""
        if len({model.model_id for model in self.models}) != len(self.models) or any(
            len(set(model.efforts)) != len(model.efforts) for model in self.models
        ):
            raise ValueError("Antigravity 모델 또는 추론 강도가 중복되었습니다.")
        return self


CodexModelId = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,95}$")]
CodexEffort = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")]


class CodexOptions(RuntimeContract):
    """계정 목록에서 선택한 모델 식별자와 선택적 추론 강도 설정"""

    model_id: CodexModelId
    effort: CodexEffort | None = None


class CodexModel(RuntimeContract):
    """공식 모델 목록에서 모델 식별자와 허용 강도만 공개"""

    model_id: CodexModelId
    efforts: Annotated[list[CodexEffort], Field(max_length=16)]


class CodexModelCatalog(RuntimeContract):
    """중복과 비정상 응답을 차단하는 계정별 Codex 모델 목록"""

    models: Annotated[list[CodexModel], Field(max_length=100)]

    @model_validator(mode="after")
    def check_unique_models(self) -> "CodexModelCatalog":
        """브라우저 선택 값에 같은 모델이나 강도가 중복되는 응답 거절"""
        if len({model.model_id for model in self.models}) != len(self.models) or any(
            len(set(model.efforts)) != len(model.efforts) for model in self.models
        ):
            raise ValueError("Codex 모델 또는 추론 강도가 중복되었습니다.")
        return self


class RuntimeProfile(RuntimeContract):
    """실행기에 연결할 프로필 이름과 런타임 종류"""

    profile_id: ProfileId
    runtime: RuntimeKind
    antigravity: AntigravityOptions | None = None

    @model_validator(mode="after")
    def check_runtime_options(self) -> "RuntimeProfile":
        """Antigravity 실행기에서만 해당 모델 설정 허용"""
        if self.antigravity is not None and self.runtime != "antigravity_cli":
            raise ValueError("Antigravity 모델은 Antigravity CLI 프로필에만 지정할 수 있습니다.")
        return self

    @property
    def capability(self) -> RuntimeCapability:
        """API 텍스트 생성과 CLI·샘플의 읽기 전용 작업 공간 접근 구분"""
        return "text" if self.runtime == "api" else "workspace_read"


class RuntimeSelection(RuntimeContract):
    """기존 명령·사용자 직접 지정·프로젝트 규칙에 의한 선택 구분"""

    mode: SelectionMode = "legacy"
    profile_id: ProfileId | None = None

    @model_validator(mode="after")
    def check_manual_profile(self) -> "RuntimeSelection":
        """직접 선택에서만 사용자가 지정한 프로필 ID 허용"""
        if (self.mode == "manual") != (self.profile_id is not None):
            raise ValueError("직접 선택 모드에서만 프로필 ID를 지정해 주세요.")
        return self


class RuntimeAttempt(RuntimeContract):
    """작업·논리 실행·개별 시도의 식별자, 활성 Lease 토큰은 호출자 내부에 유지"""

    task_id: ExecutionId
    run_id: ExecutionId
    attempt_id: ExecutionId


class RuntimeRun(RuntimeAttempt):
    """논리 실행의 현재 시도·선택 프로필·상태 및 이벤트 커서 스냅샷"""

    attempt_number: Annotated[int, Field(ge=1)]
    profile_id: ProfileId
    runtime: RuntimeKind
    selection_mode: SelectionMode
    status: RuntimeStatus
    last_seq: Annotated[int, Field(ge=1)]
    error_code: RuntimeErrorCode | None = None
    quota_reset_at: QuotaResetAt | None = None


class RuntimeEvent(RuntimeContract):
    """논리 실행의 단조 증가 순번과 원문을 제외한 상태 이벤트"""

    run_id: ExecutionId
    attempt_id: ExecutionId
    seq: Annotated[int, Field(ge=1)]
    kind: EventKind
    error_code: RuntimeErrorCode | None = None

    @model_validator(mode="after")
    def check_failure_code(self) -> "RuntimeEvent":
        """실패·시간 초과 이벤트에만 정규화된 오류 코드 요구"""
        if (self.kind in ("failed", "timed_out")) != (self.error_code is not None):
            raise ValueError("실패 또는 시간 초과에만 오류 코드를 지정해 주세요.")
        return self


class RuntimeWorkspace(RuntimeContract):
    """실행기에서 검토할 논리 작업 공간과 고정 스냅샷 참조"""

    workspace_id: Annotated[str, Field(min_length=1, max_length=128)]
    snapshot_sha: SnapshotSha


class RuntimeCommandChoice(RuntimeContract):
    """명령 등록에서 고정한 선택 결과와 승인된 읽기 스냅샷"""

    selection: RuntimeSelection
    profile: RuntimeProfile
    project_id: ProfileId | None = None
    workspace: RuntimeWorkspace | None = None
    runner_id: ProfileId | None = None  # 새 CLI 명령의 등록 실행기 참조, 이전 행은 필드 자체가 없음


class RuntimeCommandInput(RuntimeSelection):
    """브라우저가 명령과 함께 지정하는 실행 선택 방식과 필요 기능"""

    mode: Literal["manual", "automatic"]
    capability: RuntimeCapability


class MountedWorkspaceGrant(RuntimeContract):
    """검증 Runner가 봉인본과 비교할 프로젝트 경계 및 작업별 승인 증거"""

    project_id: ProfileId
    repo_id: Annotated[int, Field(gt=0)]
    installation_id: Annotated[int, Field(gt=0)]
    content_sha256: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    mode: Literal["A", "B", "C"]
    approved_until: Annotated[int, Field(gt=0)] | None = None


class RuntimeRequest(RuntimeContract):
    """실행기에 전달할 시도·권한 및 마감 시각, Lease와 인증정보는 포함하지 않음"""

    attempt: RuntimeAttempt
    profile: RuntimeProfile
    instruction: Annotated[str, Field(min_length=1)]
    permission_profile: Literal["text-only", "read-only"]
    deadline: Annotated[int, Field(gt=0)]  # Unix epoch 초
    workspace: RuntimeWorkspace | None = None
    mounted_grant: MountedWorkspaceGrant | None = None

    @model_validator(mode="after")
    def check_workspace(self) -> "RuntimeRequest":
        """읽기 전용 실행기에만 승인된 작업 공간 스냅샷 요구"""
        reads_workspace = self.profile.capability == "workspace_read"
        if reads_workspace != (self.workspace is not None) or reads_workspace != (self.permission_profile == "read-only"):
            raise ValueError("작업 공간을 읽는 프로필에만 읽기 전용 권한과 스냅샷을 함께 지정해 주세요.")
        if self.mounted_grant is not None:
            grant = self.mounted_grant
            if (
                self.profile.runtime != "fixture" or not reads_workspace
                or (grant.mode == "A") != (grant.approved_until is not None)
                or (grant.approved_until is not None and self.deadline > grant.approved_until)
            ):
                raise ValueError("봉인 작업공간 검증 요청의 권한 범위를 확인해 주세요.")
        return self


class RuntimeResult(RuntimeContract):
    """실행기가 반환하는 시도별 종료 상태, 요약 및 분류된 실패 사유"""

    attempt: RuntimeAttempt
    status: TerminalStatus
    summary: str | None = None
    error_code: RuntimeErrorCode | None = None
    quota_reset_at: QuotaResetAt | None = None


class RunnerAttemptStatus(RuntimeContract):
    """Runner가 보관하는 동일 시도의 상태와 확인 가능한 종료 결과"""

    runtime: RuntimeKind
    attempt: RuntimeAttempt
    state: Literal["unknown", "running", "finished"]
    result: RuntimeResult | None = None

    @model_validator(mode="after")
    def check_result(self) -> "RunnerAttemptStatus":
        """종료 응답은 조회 요청과 같은 시도의 결과만 허용"""
        if (self.state == "finished") != (self.result is not None) or (
            self.result is not None and self.result.attempt != self.attempt
        ):
            raise ValueError("시도 상태와 결과가 일치해야 합니다.")
        return self


class RuntimeReadiness(RuntimeContract):
    """실행 준비 여부와 정규화된 불가 사유, 인증정보 원문 제외"""

    ready: bool
    error_code: RuntimeErrorCode | None = None


class SubscriptionReadiness(RuntimeReadiness):
    """신뢰된 CLI 실행기가 확인한 개인 구독과 포함량 상태"""

    auth_mode: Literal["chatgpt", "google", "api_key", "unknown"] = "unknown"
    account_state: Literal["authenticated", "login_required", "pending", "expired", "unknown"] | None = None
    paid_subscription: bool = False
    credits_blocked: bool = False
    included_quota_available: bool | None = None
    checked_at: Annotated[int, Field(gt=0)] | None = None
    quota_reset_at: QuotaResetAt | None = None


@dataclass(frozen=True)
class SubscriptionLimitObservation:
    """최근 실행의 구독 한도 소진 기록과 공급자가 알려 준 갱신 시각"""

    observed_at: int
    reset_at: int | None

    def waiting_for_reset(self, now: float) -> bool:
        """공급자가 알려 준 공유 한도 갱신 시각이 아직 남았는지 확인"""
        return self.reset_at is not None and now < self.reset_at


class AgentRuntime(Protocol):
    """런타임 어댑터가 구현할 실행·취소·상태·이벤트 동기 계약"""

    def execute(self, request: RuntimeRequest) -> RuntimeResult:
        """현재 시도의 선택된 프로필로 단건 실행"""
        ...

    def cancel(self, attempt: RuntimeAttempt) -> bool:
        """지정한 시도의 실행 종료 요청"""
        ...

    def status(self, attempt: RuntimeAttempt) -> RuntimeStatus | None:
        """재전송 전 기존 시도 상태 확인"""
        ...

    def readiness(self, profile: RuntimeProfile) -> RuntimeReadiness:
        """프로필의 실행 준비 여부 조회"""
        ...

    def events(self, run_id: str, *, after_seq: int = 0) -> Iterable[RuntimeEvent]:
        """논리 실행에서 마지막 수신 순번 이후의 정규화 이벤트 조회"""
        ...
