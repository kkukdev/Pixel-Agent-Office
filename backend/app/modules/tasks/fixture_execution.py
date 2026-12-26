"""명시적으로 지정한 샘플 명령 한 건의 점유와 Agent Server 결과 반영 모듈"""

from uuid import UUID

from app.core.database import engine
from app.core.operational_log import log_event, trace_external_request
from app.modules.agents.agent_settings import AgentSettingsError, load_agent_settings
from app.modules.runtimes.contracts import RuntimeEvent, RuntimeProfile, RuntimeSelection
from app.modules.runtimes.fixture_client import FIXTURE_PROFILE, FixtureRunnerClient, FixtureRunnerError
from app.modules.runtimes.runtime_repository import append_runtime_event, reserve_runtime_attempt
from app.modules.scheduling.scheduler_settings import load_scheduler_settings
from app.modules.tasks.command_outcome import CommandExecutionStatus, persist_command_outcome
from app.modules.tasks.command_repository import claim_next_command_task
from app.workers.task_leases import TaskLeaseLostError


def run_fixture_command_task(task_id: UUID, runner: FixtureRunnerClient) -> tuple[str, CommandExecutionStatus] | None:
    """지정한 샘플 UUID만 점유하고 기존 Lease 결과 저장 경로로 반영"""
    settings = load_agent_settings()
    role = next((item for item in settings.roles if item.role_id == "developer"), None)
    if role is None:
        raise AgentSettingsError("읽기 테스트에는 Developer 역할 설정이 필요합니다.")

    scheduler = load_scheduler_settings()
    with engine.begin() as connection:
        task = claim_next_command_task(
            connection,
            role_id=role.role_id,
            model=f"runner:{FIXTURE_PROFILE}",
            max_concurrent_tasks=scheduler.max_concurrent_tasks,
            max_role_parallel_runs=role.max_parallel_runs,
            max_model_parallel_runs=1,
            seat_role=role,
            fixture_task_id=str(task_id),
        )
        if task is None:
            return None

        # 작업 점유와 실행 예약을 함께 확정하고 최초 예약에만 샘플 호출 허용
        reservation = reserve_runtime_attempt(
            connection,
            task_id=task.task_id,
            lease_token=task.lease_token,
            profile=RuntimeProfile(profile_id=FIXTURE_PROFILE, runtime="fixture"),
            selection=RuntimeSelection(mode="manual", profile_id=FIXTURE_PROFILE),
        )
        run = reservation.run
        started = RuntimeEvent(run_id=run.run_id, attempt_id=run.attempt_id, seq=run.last_seq + 1, kind="started")
        if not reservation.created or not append_runtime_event(connection, started, lease_token=task.lease_token):
            raise TaskLeaseLostError("읽기 테스트를 시작할 유효한 실행 시도가 없습니다.")

    result = None
    error_code = None
    try:
        with trace_external_request(task.task_id, "agent_server", FIXTURE_PROFILE):
            result = runner.read_fixture()
    except FixtureRunnerError as error:
        error_code = error.code

    terminal = RuntimeEvent(
        run_id=run.run_id, attempt_id=run.attempt_id, seq=started.seq + 1,
        kind="completed" if error_code is None else "failed", error_code=error_code,
    )
    # 세부 런타임 상태와 작업 상세·SSE 이력은 모두 반영하거나 함께 롤백
    with engine.begin() as connection:
        if not append_runtime_event(connection, terminal, lease_token=task.lease_token):
            raise TaskLeaseLostError("읽기 테스트 실행 임대를 잃어 결과를 저장하지 못했습니다.")
        status = persist_command_outcome(
            connection, task, role_id=role.role_id, plan=None, result=result, error_code=error_code, retryable=False,
        )
    log_event(
        "task_outcome", worker="unified", service="agent_server", operation=FIXTURE_PROFILE,
        task_id=task.task_id, role_id=role.role_id, status=status, error_code=error_code,
    )
    return task.task_id, status
