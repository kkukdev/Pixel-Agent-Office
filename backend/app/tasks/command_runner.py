from logging import getLogger
from typing import Literal

from app.agent_settings import AgentSettingsError, load_agent_settings
from app.database import engine
from app.integrations.nvidia import LLMProviderError, complete_nvidia_text
from app.tasks.command_repository import claim_next_command_task, requeue_expired_command_tasks
from app.tasks.scheduler_settings import load_scheduler_settings
from app.tasks.task_leases import TaskLeaseLostError, finish_task_lease


logger = getLogger(__name__)


def run_next_command_task(
    *,
    role_id: str,
    model: str,
) -> tuple[str, Literal["completed", "failed"]] | None:
    """대기 중인 독립 명령 한 건의 답변을 생성하고 작업 결과로 저장한다."""
    scheduler = load_scheduler_settings()
    agents = load_agent_settings()
    role = next((role for role in agents.roles if role.role_id == role_id), None)
    if role is None:
        raise AgentSettingsError("오피스에 설정된 역할 ID를 지정해 주세요.")

    with engine.begin() as connection:
        requeue_expired_command_tasks(connection, role_id)
        task = claim_next_command_task(
            connection,
            role_id=role_id,
            model=model,
            max_concurrent_tasks=scheduler.max_concurrent_tasks,
            max_role_parallel_runs=role.max_parallel_runs,
            max_model_parallel_runs=scheduler.model_max_parallel_runs.get(model),
        )
    if task is None:
        return None

    result = None
    error_code = None
    try:
        result = complete_nvidia_text(
            model=model,
            messages=[
                {
                    "role": "system",
                    "content": (
                        f"당신의 역할은 {role.label}입니다. 명령 한 건에 한국어 마크다운으로 답하세요. "
                        "제공된 자료 범위에서 답하고 추가 자료가 필요하면 필요한 내용을 알려 주세요. "
                        "외부 시스템에 접근하거나 어떤 변경을 실행했다고 말하지 마세요."
                    ),
                },
                {"role": "user", "content": task.instruction},
            ],
            max_tokens=2048,
        )
    except LLMProviderError as error:
        error_code = error.code
    except Exception as error:
        logger.error("명령 실행 실패 task_id=%s error=%s", task.task_id, type(error).__name__)
        error_code = "command_execution_failed"

    with engine.begin() as connection:
        saved = finish_task_lease(
            connection,
            task.task_id,
            lease_token=task.lease_token,
            task_kind="direct",
            result_markdown=result,
            error_code=error_code,
        )
    if not saved:
        raise TaskLeaseLostError("명령의 실행 임대를 잃어 결과를 저장하지 못했습니다.")

    return task.task_id, "completed" if error_code is None else "failed"
