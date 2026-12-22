"""역할 명령 대기열 단건·병렬 상시 처리 CLI 워커 모듈"""

import argparse
import sys
from functools import partial

from app.modules.agents.agent_settings import AgentSettingsError
from app.infrastructure.llm.llm import LLMProviderError
from app.infrastructure.llm.llm_providers import require_provider_key
from app.core.operational_log import configure_worker_logging, log_event
from app.modules.providers.provider_settings import ProviderSettingsError, resolve_role_models
from app.modules.tasks.command_runner import (
    claim_next_command_execution,
    execute_claimed_command_task,
    run_next_command_task,
)
from app.modules.scheduling.scheduler_settings import SchedulerSettingsError
from app.workers.task_leases import TaskLeaseLostError
from app.workers.worker_loop import watch_parallel_tasks


def main() -> int:
    """역할 명령 워커 CLI 인자 파싱 및 단건 또는 병렬 감시 실행"""
    parser = argparse.ArgumentParser(description="대기 중인 역할 명령 실행")
    parser.add_argument("--role", required=True, help="실행할 역할 ID (예: researcher)")
    parser.add_argument("--model", help="역할 설정 대신 사용할 NVIDIA 모델 ID")
    parser.add_argument("--watch", action="store_true", help="종료 요청까지 대기열을 계속 확인")
    args = parser.parse_args()

    if args.watch:
        configure_worker_logging()

    claim_next = partial(claim_next_command_execution, role_id=args.role, model=args.model)
    worker = f"command:{args.role}"
    try:
        require_provider_key(resolve_role_models(args.role, args.model).primary.provider)
        if args.watch:
            return watch_parallel_tasks(worker, claim_next, execute_claimed_command_task)
        result = run_next_command_task(role_id=args.role, model=args.model)
    except (AgentSettingsError, LLMProviderError, ProviderSettingsError, SchedulerSettingsError) as error:
        log_event("worker_failed", worker=worker, error_code="configuration", error_type=type(error).__name__)
        parser.error(str(error))
    except TaskLeaseLostError as error:
        print(str(error), file=sys.stderr)
        return 1

    if result is None:
        print("지금 실행할 수 있는 대기 명령이 없습니다.")
        return 0

    task_id, status = result
    print(f"{task_id} {status}")
    return 1 if status == "failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
