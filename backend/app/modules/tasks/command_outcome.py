"""역할 명령 결과의 임대 검증, PM 계획 진행 및 리서치 시도 저장 모듈"""

from typing import Literal, get_args

from sqlalchemy.engine import Connection

from app.modules.orchestration.handoff_repository import publish_step_handoffs, read_plan_snapshot
from app.modules.orchestration.plan_repository import TaskPlanRequest, advance_task_plan, attach_task_plan
from app.modules.orchestration.snapshot_qa_repository import store_review_result, set_qa_phase
from app.modules.runtimes.contracts import RuntimeErrorCode, RuntimeEvent, RuntimeRun, TerminalStatus
from app.modules.runtimes.qa_contracts import SnapshotQaResult
from app.modules.runtimes.runtime_profiles import RuntimeProfileError
from app.modules.runtimes.runtime_repository import append_runtime_event
from app.modules.scheduling.research_retry_repository import finish_research_attempt
from app.modules.tasks.command_repository import ClaimedCommandTask
from app.workers.task_leases import TaskLeaseLostError, finish_task_lease


CommandExecutionStatus = Literal["completed", "failed", "waiting_children", "waiting_retry"]


def persist_runtime_terminal(
    connection: Connection, task: ClaimedCommandTask, run: RuntimeRun, *, status: TerminalStatus, error_code: str | None,
    quota_reset_at: int | None = None,
) -> None:
    """기존 작업 결과를 확정할 연결에 정규화한 런타임 종료 이벤트 반영"""
    event_error = None
    if status in ("failed", "timed_out"):
        event_error = error_code if error_code in get_args(RuntimeErrorCode) else "execution_failed"
    event = RuntimeEvent(
        run_id=run.run_id, attempt_id=run.attempt_id, seq=run.last_seq + 1, kind=status, error_code=event_error,
    )
    if not append_runtime_event(connection, event, lease_token=task.lease_token, quota_reset_at=quota_reset_at):
        raise TaskLeaseLostError("런타임 실행 임대를 잃어 결과를 저장하지 못했습니다.")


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
    runtime_run: RuntimeRun | None = None,
    qa_result: SnapshotQaResult | None = None,
) -> CommandExecutionStatus:
    """같은 연결에서 임대 토큰을 검증하고 명령 결과·이력과 후속 상태 반영"""
    if plan is not None:
        try:
            # 정책 불일치로 계획 부착에 실패한 경우 하위 행과 임대 반환만 되돌린 뒤 부모를 실패 처리
            with connection.begin_nested():
                if not attach_task_plan(connection, task.task_id, plan, lease_token=task.lease_token):
                    raise TaskLeaseLostError("PM 작업의 실행 임대를 잃어 계획을 저장하지 못했습니다.")
            return "waiting_children"
        except RuntimeProfileError:
            error_code = "invalid_plan"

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
        if error_code is None and read_plan_snapshot(connection, task.parent_task_id) is not None:
            if runtime_run is None or runtime_run.task_id != task.task_id:
                raise ValueError("스냅샷 계획의 단계에는 완료된 런타임 실행 시도가 필요합니다.")
            if qa_result is not None:
                store_review_result(connection, task.task_id, qa_result)
            publish_step_handoffs(connection, task.parent_task_id, runtime_run, result or "")
        advance_task_plan(connection, task.parent_task_id)
    elif task.routing_mode == "orchestrated" and error_code is not None:
        set_qa_phase(connection, task.task_id, "failed")
    return "completed" if error_code is None else "failed"
