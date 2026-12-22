"""역할 명령 결과의 임대 검증, PM 계획 진행 및 리서치 시도 저장 모듈"""

from typing import Literal

from sqlalchemy.engine import Connection

from app.modules.orchestration.plan_repository import TaskPlanRequest, advance_task_plan, attach_task_plan
from app.modules.scheduling.research_retry_repository import finish_research_attempt
from app.modules.tasks.command_repository import ClaimedCommandTask
from app.workers.task_leases import TaskLeaseLostError, finish_task_lease


CommandExecutionStatus = Literal["completed", "failed", "waiting_children", "waiting_retry"]


def persist_command_outcome(
    connection: Connection,
    task: ClaimedCommandTask,
    *,
    role_id: str,
    plan: TaskPlanRequest | None,
    result: str | None,
    error_code: str | None,
    retryable: bool,
    search_trace_json: str | None = None,
) -> CommandExecutionStatus:
    """같은 연결에서 임대 토큰을 검증하고 명령 결과·이력과 후속 상태 반영"""
    if plan is not None:
        if not attach_task_plan(connection, task.task_id, plan, lease_token=task.lease_token):
            raise TaskLeaseLostError("PM 작업의 실행 임대를 잃어 계획을 저장하지 못했습니다.")
        return "waiting_children"

    # 정기 리서치 소속 작업이면 재시도 정책 및 시도 이력 저장 경로 우선 처리
    outcome = (
        finish_research_attempt(
            connection, task.task_id, lease_token=task.lease_token,
            result_markdown=result, error_code=error_code, retryable=retryable,
            search_trace_json=search_trace_json,
        )
        if role_id == "researcher"
        else None
    )
    if outcome is not None:
        return outcome

    if not finish_task_lease(
        connection, task.task_id, lease_token=task.lease_token, task_kind=task.routing_mode,
        result_markdown=result, error_code=error_code,
        search_trace_json=search_trace_json,
    ):
        raise TaskLeaseLostError("명령의 실행 임대를 잃어 결과를 저장하지 못했습니다.")
    if task.parent_task_id is not None:
        advance_task_plan(connection, task.parent_task_id)
    return "completed" if error_code is None else "failed"
