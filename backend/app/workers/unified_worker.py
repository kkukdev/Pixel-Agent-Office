"""PR 리뷰·전 역할 명령·정기 리서치를 단일 스레드 풀로 공정 처리하는 통합 워커 모듈"""

import argparse
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from threading import Event
from typing import Literal

from app.modules.agents.agent_settings import AgentSettingsError, load_agent_settings
from app.infrastructure.llm.llm import LLMProviderError
from app.infrastructure.llm.llm_providers import provider_has_key
from app.core.operational_log import configure_worker_logging, log_event
from app.modules.providers.provider_settings import ProviderSettingsError, resolve_role_models
from app.modules.tasks.command_runner import (
    ClaimedCommandExecution,
    claim_next_command_execution,
    execute_claimed_command_task,
)
from app.modules.reviews.review_runner import (
    ClaimedReviewExecution,
    claim_next_review_execution,
    execute_claimed_review_task,
)
from app.modules.scheduling.scheduler_settings import SchedulerSettingsError, load_scheduler_settings
from app.workers.task_leases import TaskLeaseLostError
from app.workers.worker_loop import (
    DEFAULT_MAX_WORKERS,
    POLL_INTERVAL_SECONDS,
    watch_parallel_tasks,
)


UnifiedLaneKind = Literal["review", "command"]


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

    @property
    def task_id(self) -> str:
        """점유된 내부 리뷰 또는 명령 작업 ID 반환"""
        if self.review is not None:
            return self.review.task.task_id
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
    assert claimed.command is not None
    return execute_claimed_command_task(claimed.command)


def run_next_unified_task(
    *,
    roles: Sequence[str] | None = None,
    include_reviews: bool = True,
    model: str | None = None,
) -> tuple[str, str] | None:
    """통합 워커 기준으로 실행 가능한 다음 작업 1건 점유·실행 및 결과 반환"""
    claimer = UnifiedTaskClaimer(roles=roles, include_reviews=include_reviews, model=model)
    claimed = claimer.claim_next()
    if claimed is None:
        return None
    return execute_claimed_unified_task(claimed)


def watch_unified_tasks(
    *,
    roles: Sequence[str] | None = None,
    include_reviews: bool = True,
    model: str | None = None,
    max_workers: int = DEFAULT_MAX_WORKERS,
    poll_interval_seconds: float = POLL_INTERVAL_SECONDS,
    stop_event: Event | None = None,
) -> int:
    """단일 스레드 풀에서 리뷰·전 역할 명령·정기 리서치를 상시 병렬 처리"""
    claimer = UnifiedTaskClaimer(roles=roles, include_reviews=include_reviews, model=model)
    return watch_parallel_tasks(
        "unified",
        claimer.claim_next,
        execute_claimed_unified_task,
        max_workers=max_workers,
        poll_interval_seconds=poll_interval_seconds,
        stop_event=stop_event,
    )


def _validate_startup_configuration(
    *,
    roles: Sequence[str] | None,
    include_reviews: bool,
    model: str | None,
) -> list[str]:
    """워커 기동 전 에이전트·스케줄러 설정 유효성과 지정 역할 ID 존재 여부 검증"""
    load_scheduler_settings()
    agents = load_agent_settings()
    configured_roles = [role.role_id for role in agents.roles]

    if roles is not None:
        unknown = [role_id for role_id in roles if role_id not in configured_roles]
        if unknown:
            raise AgentSettingsError(f"오피스에 설정되지 않은 역할 ID가 포함됐습니다: {', '.join(unknown)}")
        active_roles = list(dict.fromkeys(roles))
    else:
        active_roles = configured_roles

    if not include_reviews and not active_roles:
        raise AgentSettingsError("실행할 리뷰 또는 역할 명령 레인을 1개 이상 포함해 주세요.")

    roles_to_check = list(active_roles)
    if include_reviews and "developer" not in roles_to_check:
        roles_to_check.append("developer")

    has_any_key = False
    for role_id in roles_to_check:
        role_models = resolve_role_models(role_id, model)
        if provider_has_key(role_models.primary.provider):
            has_any_key = True
            break
        if role_models.fallback is not None and provider_has_key(role_models.fallback.provider):
            has_any_key = True
            break

    if not has_any_key:
        log_event("worker_provider_keys_missing", worker="unified", status="waiting_keys")

    return active_roles


def main() -> int:
    """통합 워커 CLI 인자 파싱 및 단건 또는 병렬 감시 실행"""
    parser = argparse.ArgumentParser(description="리뷰·전 역할 명령·정기 리서치 통합 워커 실행")
    parser.add_argument(
        "--roles",
        nargs="+",
        help="처리할 역할 ID 목록(생략 시 config/agents.yaml 전체 역할 처리)",
    )
    parser.add_argument(
        "--no-reviews",
        action="store_true",
        help="PR 리뷰 레인을 제외하고 역할 명령·정기 리서치만 처리",
    )
    parser.add_argument("--model", help="역할 설정 대신 사용할 NVIDIA 모델 ID")
    parser.add_argument(
        "--max-workers",
        type=int,
        default=DEFAULT_MAX_WORKERS,
        help=f"단일 스레드 풀 최대 동시 실행 워커 수(기본값: {DEFAULT_MAX_WORKERS})",
    )
    parser.add_argument("--watch", action="store_true", help="종료 요청까지 대기열을 계속 확인")
    args = parser.parse_args()

    if args.watch:
        configure_worker_logging()

    include_reviews = not args.no_reviews
    try:
        _validate_startup_configuration(
            roles=args.roles,
            include_reviews=include_reviews,
            model=args.model,
        )
        if args.watch:
            return watch_unified_tasks(
                roles=args.roles,
                include_reviews=include_reviews,
                model=args.model,
                max_workers=args.max_workers,
            )
        result = run_next_unified_task(
            roles=args.roles,
            include_reviews=include_reviews,
            model=args.model,
        )
    except (
        AgentSettingsError,
        LLMProviderError,
        ProviderSettingsError,
        SchedulerSettingsError,
        ValueError,
    ) as error:
        log_event("worker_failed", worker="unified", error_code="configuration", error_type=type(error).__name__)
        parser.error(str(error))
    except TaskLeaseLostError as error:
        print(str(error), file=sys.stderr)
        return 1

    if result is None:
        print("지금 실행할 수 있는 대기 작업이 없습니다.")
        return 0

    task_id, status = result
    print(f"{task_id} {status}")
    return 1 if status == "failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
