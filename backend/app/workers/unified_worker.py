"""PR 리뷰·전 역할 명령·정기 리서치를 단일 스레드 풀로 공정 처리하는 통합 워커 모듈"""

import argparse
import os
import sys
from collections.abc import Sequence
from threading import Event
from uuid import UUID

from app.modules.agents.agent_settings import AgentSettingsError, load_agent_settings
from app.infrastructure.llm.llm import LLMProviderError
from app.infrastructure.llm.llm_providers import provider_has_key
from app.core.operational_log import configure_worker_logging, log_event
from app.modules.artifacts.maintenance import ArtifactMaintenance
from app.modules.providers.provider_settings import ProviderSettingsError, resolve_role_models
from app.modules.runtimes.contracts import RuntimeSelection
from app.modules.runtimes.fixture_client import FIXTURE_PORT, FixtureRunnerClient
from app.modules.scheduling.scheduler_settings import SchedulerSettingsError, load_scheduler_settings
from app.modules.tasks.fixture_execution import run_fixture_command_task
from app.modules.tasks.runtime_execution import run_runtime_command_task
from app.workers.task_leases import TaskLeaseLostError
from app.workers.unified_dispatch import (
    ClaimedUnifiedExecution as ClaimedUnifiedExecution,
    UnifiedLane as UnifiedLane,
    UnifiedLaneKind as UnifiedLaneKind,
    UnifiedTaskClaimer,
    execute_claimed_unified_task,
)
from app.workers.worker_loop import (
    DEFAULT_MAX_WORKERS,
    POLL_INTERVAL_SECONDS,
    watch_parallel_tasks,
)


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
    maintenance = ArtifactMaintenance()

    def claim_with_maintenance() -> ClaimedUnifiedExecution | None:
        """워커에 실행 여유가 있을 때 보관 기한 정리 후 다음 작업 점유"""
        maintenance.sweep_if_due()
        return claimer.claim_next()

    return watch_parallel_tasks(
        "unified",
        claim_with_maintenance,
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
    parser.add_argument("--fixture-task-id", type=UUID, help="지정한 읽기 전용 테스트 명령 한 건만 실행")
    parser.add_argument("--fixture-runner-port", type=int, help=f"테스트 Agent Server 루프백 포트(기본 {FIXTURE_PORT})")
    parser.add_argument("--runtime-task-id", type=UUID, help="지정한 독립 직접 명령 한 건에 런타임 프로필 적용")
    selection_group = parser.add_mutually_exclusive_group()
    selection_group.add_argument("--runtime-profile", help="직접 선택할 런타임 프로필")
    selection_group.add_argument("--runtime-auto", action="store_true", help="프로젝트 규칙으로 런타임 프로필 선택")
    parser.add_argument("--runtime-capability", choices=("text", "workspace_read"), help="요청 기능(기본 text)")
    args = parser.parse_args()

    if args.fixture_task_id is None and args.fixture_runner_port is not None:
        parser.error("--fixture-runner-port는 --fixture-task-id와 함께 지정해 주세요.")
    if args.fixture_task_id is not None and (args.watch or args.roles is not None or args.model is not None):
        parser.error("읽기 테스트 단건 모드에서는 --watch, --roles, --model을 지정할 수 없습니다.")
    if args.runtime_task_id is None and (args.runtime_profile is not None or args.runtime_auto or args.runtime_capability):
        parser.error("런타임 선택 옵션에는 --runtime-task-id가 필요합니다.")
    if args.runtime_task_id is not None and (args.fixture_task_id or args.watch or args.roles is not None or args.model):
        parser.error("런타임 단건 모드는 읽기 테스트·감시·역할·모델 오버라이드와 함께 사용할 수 없습니다.")

    if args.watch:
        configure_worker_logging()

    include_reviews = not args.no_reviews
    try:
        if args.fixture_task_id is not None:
            runner = FixtureRunnerClient(
                token=os.getenv("AGENT_SERVER_POC_TOKEN", ""),
                port=args.fixture_runner_port if args.fixture_runner_port is not None else FIXTURE_PORT,
            )
            result = run_fixture_command_task(args.fixture_task_id, runner)
        elif args.runtime_task_id is not None:
            if args.runtime_profile is not None:
                selection = RuntimeSelection(mode="manual", profile_id=args.runtime_profile)
            else:
                selection = RuntimeSelection(mode="automatic" if args.runtime_auto else "legacy")
            result = run_runtime_command_task(
                args.runtime_task_id, selection=selection, capability=args.runtime_capability or "text",
            )
        else:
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
            result = run_next_unified_task(roles=args.roles, include_reviews=include_reviews, model=args.model)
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
        if args.fixture_task_id is not None or args.runtime_task_id is not None:
            print("지정한 단건 작업의 대기 상태, 실행 이력 및 한도에 여유가 있는지 확인해 주세요.", file=sys.stderr)
            return 1
        print("지금 실행할 수 있는 대기 작업이 없습니다.")
        return 0

    task_id, status = result
    print(f"{task_id} {status}")
    return 1 if status == "failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
