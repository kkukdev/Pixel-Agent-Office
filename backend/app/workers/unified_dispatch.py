"""통합 워커의 공정 레인 순회, 작업 점유 및 도메인 실행 위임 모듈"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from app.core.operational_log import log_event
from app.modules.agents.agent_settings import AgentSettingsError, load_agent_settings
from app.modules.tasks.command_runner import (
    ClaimedCommandExecution,
    claim_next_command_execution,
    execute_claimed_command_task,
)
from app.modules.tasks.runtime_execution import (
    ClaimedRuntimeCommand, claim_next_runtime_command, execute_claimed_runtime_command,
)
from app.modules.reviews.review_runner import (
    ClaimedReviewExecution,
    claim_next_review_execution,
    execute_claimed_review_task,
)


UnifiedLaneKind = Literal["review", "command", "runtime"]


@dataclass(frozen=True)
class UnifiedLane:
    """통합 워커가 라운드로빈으로 순회하는 단일 작업 큐 레인"""

    kind: UnifiedLaneKind
    role_id: str | None = None


@dataclass(frozen=True)
class ClaimedUnifiedExecution:
    """단일 스레드 풀 워커로 전달할 점유 완료 통합 실행 단위"""

    kind: UnifiedLaneKind
    review: ClaimedReviewExecution | None = None
    command: ClaimedCommandExecution | None = None
    runtime: ClaimedRuntimeCommand | None = None

    @property
    def task_id(self) -> str:
        """점유된 내부 리뷰 또는 명령 작업 ID 반환"""
        if self.review is not None:
            return self.review.task.task_id
        if self.runtime is not None:
            return self.runtime.task.task_id
        assert self.command is not None
        return self.command.task.task_id


class UnifiedTaskClaimer:
    """리뷰와 전체 역할 명령 대기열을 공정 라운드로빈으로 순회하며 1건씩 점유하는 클레이머"""

    def __init__(
        self,
        *,
        roles: Sequence[str] | None = None,
        include_reviews: bool = True,
        model: str | None = None,
    ) -> None:
        """통합 클레이머 초기화

        Args:
            roles: 처리할 역할 ID 제한 목록(미지정 시 `config/agents.yaml` 전체 역할 동적 조회)
            include_reviews: PR 리뷰 레인 포함 여부
            model: 테스트 또는 수동 지정용 NVIDIA 모델 ID 재정의
        """
        self._roles_filter = tuple(dict.fromkeys(roles)) if roles is not None else None
        self._include_reviews = include_reviews
        self._model = model
        self._next_index = 0
        self._logged_missing_repos = False

    def _resolve_lanes(self) -> list[UnifiedLane]:
        """현재 에이전트 설정 기준 활성 레인 목록(리뷰 + 역할별 명령) 산출"""
        agents = load_agent_settings()
        configured_role_ids = [role.role_id for role in agents.roles]
        if self._roles_filter is not None:
            unknown = [role_id for role_id in self._roles_filter if role_id not in configured_role_ids]
            if unknown:
                raise AgentSettingsError(f"오피스에 설정되지 않은 역할 ID가 포함됐습니다: {', '.join(unknown)}")
            role_ids = list(self._roles_filter)
        else:
            role_ids = configured_role_ids

        lanes: list[UnifiedLane] = []
        if self._include_reviews:
            lanes.append(UnifiedLane(kind="review"))
        lanes.extend(UnifiedLane(kind="command", role_id=role_id) for role_id in role_ids)
        lanes.extend(UnifiedLane(kind="runtime", role_id=role_id) for role_id in role_ids)
        return lanes

    def _claim_lane(self, lane: UnifiedLane) -> ClaimedUnifiedExecution | None:
        """지정된 단일 레인에서 실행 가능한 작업 1건 점유 시도"""
        if lane.kind == "review":
            try:
                claimed_review = claim_next_review_execution(model=self._model)
            except FileNotFoundError:
                # 저장소 설정 파일이 아직 없는 초기 환경에서도 명령·리서치 레인은 정상 동작 유지
                if not self._logged_missing_repos:
                    log_event(
                        "unified_worker_lane_skipped",
                        worker="unified",
                        operation="review",
                        error_code="configuration",
                        status="skipped",
                    )
                    self._logged_missing_repos = True
                return None
            self._logged_missing_repos = False
            if claimed_review is None:
                return None
            return ClaimedUnifiedExecution(kind="review", review=claimed_review)

        assert lane.role_id is not None
        if lane.kind == "runtime":
            claimed_runtime = claim_next_runtime_command(lane.role_id)
            return ClaimedUnifiedExecution(kind="runtime", runtime=claimed_runtime) if claimed_runtime else None
        claimed_command = claim_next_command_execution(role_id=lane.role_id, model=self._model)
        if claimed_command is None:
            return None
        return ClaimedUnifiedExecution(kind="command", command=claimed_command)

    def claim_next(self) -> ClaimedUnifiedExecution | None:
        """공정 라운드로빈 순서로 레인을 순회해 실행 가능한 다음 작업 1건 점유"""
        lanes = self._resolve_lanes()
        if not lanes:
            return None

        lane_count = len(lanes)
        start = self._next_index % lane_count
        for offset in range(lane_count):
            index = (start + offset) % lane_count
            claimed = self._claim_lane(lanes[index])
            if claimed is not None:
                # 점유에 성공한 레인 다음 위치로 커서를 이동해 특정 역할의 슬롯 독점 방지
                self._next_index = (index + 1) % lane_count
                return claimed

        self._next_index = (start + 1) % lane_count
        return None


def execute_claimed_unified_task(claimed: ClaimedUnifiedExecution) -> tuple[str, str]:
    """점유 완료된 리뷰 또는 역할 명령 작업을 해당 실행기로 위임해 완료 처리"""
    if claimed.kind == "review":
        assert claimed.review is not None
        return execute_claimed_review_task(claimed.review)
    if claimed.kind == "runtime":
        assert claimed.runtime is not None
        return execute_claimed_runtime_command(claimed.runtime)
    assert claimed.command is not None
    return execute_claimed_command_task(claimed.command)
