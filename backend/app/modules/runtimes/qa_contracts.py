"""승인된 QA 스냅샷 자료와 외부 검토 결과의 불변 계약"""

from typing import Annotated, Literal

from pydantic import ConfigDict, Field, StringConstraints, field_validator, model_validator

from app.modules.runtimes.contracts import RuntimeContract, SnapshotSha


class QaContract(RuntimeContract):
    """입력 원문이 검증 오류 문자열에 출력되지 않는 QA 계약"""

    model_config = ConfigDict(hide_input_in_errors=True)


class QaFileDiff(QaContract):
    """승인 목록에서 고른 저장소 상대 경로와 파일별 unified diff 헝크"""

    path: str = Field(min_length=1, max_length=240, repr=False)
    patch: str = Field(min_length=1, max_length=24_000, repr=False)

    @field_validator("path")
    @classmethod
    def check_relative_path(cls, path: str) -> str:
        """역슬래시·드라이브·상위 경로가 없는 저장소 상대 경로만 수용"""
        if (
            path != path.strip() or "\\" in path or ":" in path
            or any(part in {"", ".", ".."} for part in path.split("/"))
            or any(ord(char) < 32 or ord(char) == 127 for char in path)
        ):
            raise ValueError("QA diff에는 저장소 상대 경로가 필요합니다.")
        return path


class QaSnapshotDiff(QaContract):
    """한 스냅샷에서 승인된 파일별 변경 내용"""

    snapshot_sha: SnapshotSha
    files: Annotated[tuple[QaFileDiff, ...], Field(max_length=32)]


class QaTestCheck(QaContract):
    """원본 로그에서 추출한 검사 식별자와 테스트 수"""

    name: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$", repr=False)]
    passed: Annotated[int, Field(ge=0, le=1_000_000)]
    failed: Annotated[int, Field(ge=0, le=1_000_000)]
    skipped: Annotated[int, Field(ge=0, le=1_000_000)]


class QaTestReport(QaContract):
    """고정 스냅샷에서 실행한 테스트의 정규화된 보고서"""

    snapshot_sha: SnapshotSha
    checks: Annotated[tuple[QaTestCheck, ...], Field(max_length=32)]


class ApprovedQaSnapshot(QaContract):
    """호출자가 승인과 출처를 확인한 동일 스냅샷의 변경·검사 자료"""

    snapshot_sha: SnapshotSha
    diff: QaSnapshotDiff
    test_report: QaTestReport

    @model_validator(mode="after")
    def check_material_identity(self) -> "ApprovedQaSnapshot":
        """diff와 테스트가 같은 스냅샷을 가리키고 근거 식별자가 중복되지 않는지 검증"""
        if self.snapshot_sha != self.diff.snapshot_sha or self.snapshot_sha != self.test_report.snapshot_sha:
            raise ValueError("QA 스냅샷과 자료의 스냅샷 식별자가 일치해야 합니다.")
        if len({item.path for item in self.diff.files}) != len(self.diff.files):
            raise ValueError("QA diff의 파일 경로는 중복될 수 없습니다.")
        if len({item.name for item in self.test_report.checks}) != len(self.test_report.checks):
            raise ValueError("QA 테스트 검사 식별자는 중복될 수 없습니다.")
        return self


class PreparedQaEvidence(QaContract):
    """비밀·크기 검사 뒤 검토 요청에 사용할 불변 자료와 허용 근거"""

    snapshot_sha: SnapshotSha
    payload: str = Field(repr=False)
    refs: tuple[str, ...]
    can_pass: bool


class SnapshotQaFinding(QaContract):
    """전달한 파일 또는 테스트 검사에 근거한 품질 문제"""

    evidence_ref: Annotated[str, Field(min_length=1, max_length=245)]
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class SnapshotQaResult(QaContract):
    """검토한 스냅샷의 품질 판정과 근거가 있는 문제 목록"""

    snapshot_sha: SnapshotSha
    verdict: Literal["pass", "fail", "insufficient_evidence"]
    summary: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
    findings: Annotated[tuple[SnapshotQaFinding, ...], Field(max_length=12)]
