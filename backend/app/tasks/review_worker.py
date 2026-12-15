import argparse

from app.agent_settings import AgentSettingsError
from app.integrations.llm import LLMProviderError
from app.integrations.llm_providers import require_provider_key
from app.operational_log import configure_worker_logging, log_event
from app.provider_settings import ProviderSettingsError, resolve_role_models
from app.tasks.review_runner import (
    claim_next_review_execution,
    execute_claimed_review_task,
    run_next_review_task,
)
from app.tasks.scheduler_settings import SchedulerSettingsError
from app.tasks.worker_loop import watch_parallel_tasks


def main() -> int:
    """
    대기 중인 PR 리뷰를 한 번 또는 계속 처리
    """
    parser = argparse.ArgumentParser(description="대기 중인 PR 리뷰 실행")
    parser.add_argument("--model", help="Developer 역할 설정 대신 사용할 NVIDIA 모델 ID")
    parser.add_argument("--watch", action="store_true", help="종료 요청까지 대기열을 계속 확인")
    args = parser.parse_args()

    if args.watch:
        configure_worker_logging()

    try:
        require_provider_key(resolve_role_models("developer", args.model).primary.provider)
        if args.watch:
            return watch_parallel_tasks(
                "review",
                lambda: claim_next_review_execution(model=args.model),
                execute_claimed_review_task,
            )
        result = run_next_review_task(model=args.model)
    except (AgentSettingsError, LLMProviderError, ProviderSettingsError, SchedulerSettingsError) as error:
        log_event("worker_failed", worker="review", error_code="configuration", error_type=type(error).__name__)
        parser.error(str(error))

    if result is None:
        print("지금 실행할 수 있는 대기 리뷰가 없습니다.")
        return 0

    task_id, status = result
    print(f"{task_id} {status}")
    return 0 if status == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
