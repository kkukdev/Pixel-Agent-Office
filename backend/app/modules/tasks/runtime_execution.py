"""명시적으로 지정한 직접 명령의 프로필 분배, 준비 상태와 구독 한도 처리"""

from dataclasses import dataclass
from time import time
from typing import get_args
from uuid import UUID

from pydantic import ValidationError
from ruamel.yaml.error import YAMLError
from sqlalchemy import text

from app.core import database as app_database
from app.core.database import engine
from app.core.operational_log import log_event, trace_external_request
from app.infrastructure.llm.llm import LLMProviderError
from app.infrastructure.llm.llm_providers import provider_has_key
from app.modules.agents.agent_settings import AgentRole, AgentSettingsError, load_agent_settings
from app.modules.orchestration.handoff_repository import read_plan_snapshot
from app.modules.orchestration.snapshot_qa_repository import read_review_evidence
from app.modules.permissions.permission_repository import pause_runner_read, runner_read_expiry
from app.modules.permissions.tool_permissions import runner_read_requires_approval
from app.modules.projects.repository_settings import AllowedRepository, load_allowed_repositories
from app.modules.runtimes.contracts import (
    MountedWorkspaceGrant, RuntimeAttempt, RuntimeCapability, RuntimeCommandChoice, RuntimeErrorCode, RuntimeEvent, RuntimeProfile, RuntimeRequest, RuntimeResult,
    RuntimeRun, RuntimeSelection, RuntimeWorkspace,
)
from app.modules.runtimes.gemini_qa import evaluate_prepared_qa
from app.modules.runtimes.qa_contracts import PreparedQaEvidence, SnapshotQaResult
from app.modules.runtimes.runner_transport import RunnerRequestError
from app.modules.runtimes.runtime_profiles import (
    ApiRuntimeProfile, RuntimeProfileError, active_runner_id, load_runtime_profiles, require_project_snapshot,
    select_runtime_profile,
)
from app.modules.runtimes.runtime_repository import append_runtime_event, last_subscription_limit, reserve_runtime_attempt
from app.modules.runtimes.subscription_client import (
    SUBSCRIPTION_TIMEOUT_SECONDS, SubscriptionRunner, configured_subscription_runner, probe_subscription_account,
)
from app.modules.runtimes.workspace_runner_client import (
    WORKSPACE_CHECK_INSTRUCTION, WORKSPACE_CHECK_SECONDS, configured_workspace_runner,
)
from app.modules.scheduling.scheduler_settings import SchedulerSettings, load_scheduler_settings
from app.modules.tasks.command_outcome import CommandExecutionStatus, persist_command_outcome, persist_runtime_terminal
from app.modules.tasks.command_repository import (
    SUBSCRIPTION_LEASE_PREFIX, ClaimedCommandTask, RuntimeCommandTarget, claim_next_command_task,
    read_prerequisite_results, read_runtime_command_target,
)
from app.modules.tasks.command_runner import ClaimedCommandExecution, execute_claimed_command_task
from app.modules.tasks.runtime_recovery import recover_expired_runtime, recover_runner_response
from app.modules.workspaces.workspace_store import WorkspaceOwner, WorkspaceSnapshot, read_workspace_snapshot
from app.workers.model_execution import TaskModelRunner
from app.workers.task_leases import TaskLeaseLostError


@dataclass(frozen=True)
class RunnerReadScope:
    """승인 요청과 현재 고정 작업공간을 같은 저장소·범위에 연결"""

    repo_id: int
    description: str
    snapshot: WorkspaceSnapshot | None = None


@dataclass(frozen=True)
class ClaimedRuntimeCommand:
    """통합 워커에서 단건 실행할 작업 Lease와 확정된 런타임 스냅샷"""

    task: ClaimedCommandTask
    role: AgentRole
    roles: tuple[AgentRole, ...]
    scheduler: SchedulerSettings
    run: RuntimeRun
    profile: RuntimeProfile
    workspace: RuntimeWorkspace | None
    configuration_changed: bool
    prerequisites: tuple[str, ...] = ()
    qa_evidence: PreparedQaEvidence | None = None
    choice: RuntimeCommandChoice | None = None
    read_scope: RunnerReadScope | None = None


def _project_repository(repo_id: int | None) -> AllowedRepository | None:
    """저장된 작업의 저장소 ID를 허용 목록의 프로젝트로 역조회"""
    if repo_id is None:
        return None
    try:
        repositories = load_allowed_repositories()
    except (OSError, ValueError, YAMLError):
        raise RuntimeProfileError("프로젝트 런타임 선택에 필요한 허용 저장소 설정을 확인해 주세요.") from None
    project = next((repo for repo in repositories.values() if repo.repo_id == repo_id), None)
    if project is None:
        raise RuntimeProfileError("작업의 저장소가 허용 프로젝트 목록에 없습니다.")
    return project


def _start_attempt(task: ClaimedCommandTask, run: RuntimeRun) -> RuntimeRun:
    """외부 호출 전에 기존 임대와 현재 시도의 실행 시작을 원자적으로 기록"""
    event = RuntimeEvent(run_id=run.run_id, attempt_id=run.attempt_id, seq=run.last_seq + 1, kind="started")
    with engine.begin() as connection:
        if not append_runtime_event(connection, event, lease_token=task.lease_token):
            raise TaskLeaseLostError("현재 런타임 실행 시도를 시작할 수 없습니다.")
    return run.model_copy(update={"status": "running", "last_seq": event.seq})


def _runner_read_scope(
    task_id: str, repository: AllowedRepository, profile: RuntimeProfile, workspace: RuntimeWorkspace,
    choice: RuntimeCommandChoice | None,
) -> RunnerReadScope:
    """프로젝트 파일은 봉인본이 있는 전용 검증 프로필에서만 허용"""
    snapshot = None
    if profile.runtime == "fixture":
        if not repository.workspace_checkout or choice is None:
            raise RuntimeProfileError("승인된 프로젝트의 봉인 작업공간 검증이 필요합니다.")
        snapshot = read_workspace_snapshot(WorkspaceOwner(
            project_id=repository.project_id, task_id=task_id, repo_id=repository.repo_id,
            installation_id=repository.installation_id, workspace_id=workspace.workspace_id, base_sha=workspace.snapshot_sha,
        ))
    elif repository.workspace_checkout:
        raise RuntimeProfileError("프로젝트의 고정 스냅샷은 전용 읽기 검증기에서만 열 수 있습니다.")
    binding = snapshot.content_sha256 if snapshot is not None else (choice.runner_id if choice else None)
    scope = (
        f"읽기 전용 · {repository.project_id} / {repository.installation_id} / {profile.profile_id} / "
        f"{workspace.workspace_id} / {workspace.snapshot_sha} / {binding or 'legacy'}"
    )
    return RunnerReadScope(repository.repo_id, scope, snapshot)


def _approval_deadline(task: ClaimedCommandTask, scope: RunnerReadScope | None) -> int | None:
    """외부 요청 직전에 만료된 승인과 저장소 범위가 바뀐 요청 거절"""
    if not runner_read_requires_approval(task.permission_mode):
        return None
    with engine.connect() as connection:
        expiry = runner_read_expiry(connection, task.task_id, scope.repo_id, scope.description) if scope else None
    if expiry is None or expiry <= time():
        raise RunnerRequestError("permission_denied")
    return expiry


def _check_subscription(runner: SubscriptionRunner, profile: RuntimeProfile) -> None:
    """공식 계정·유료 구독·초과 과금 차단과 신선한 포함량 확인을 모두 요구"""
    with engine.connect() as connection:
        last_limit = last_subscription_limit(connection, profile.runtime)
    # 다른 프로필에서 이미 소진된 공급자의 공유 한도에는 준비 조회도 반복하지 않음
    if last_limit is not None and last_limit.waiting_for_reset(time()):
        raise RunnerRequestError("subscription_limit", quota_reset_at=last_limit.reset_at)
    probe = probe_subscription_account(runner, profile)
    with engine.connect() as connection:
        last_limit = last_subscription_limit(connection, profile.runtime)
    error = probe.blocking_error(last_limit)
    if error is not None:
        raise error


def _stop_subscription(runner: SubscriptionRunner, attempt: RuntimeAttempt) -> None:
    """동일 실행 시도의 종료를 요청하고 종료 확인 실패는 원문 없이 기록"""
    try:
        runner.cancel(attempt)
    except RunnerRequestError as error:
        log_event("runtime_cancel_unconfirmed", worker="unified", task_id=attempt.task_id, error_code=error.code)


def _finish_selected(
    task: ClaimedCommandTask, role_id: str, run: RuntimeRun, result: RuntimeResult, *,
    qa_result: SnapshotQaResult | None = None, reconnected: bool = False, readiness_failed: bool = False,
) -> tuple[str, CommandExecutionStatus]:
    """런타임 종료와 기존 큐·SSE 이력을 같은 트랜잭션으로 반영"""
    error_code = None if result.status == "completed" else result.error_code or (
        "timeout" if result.status == "timed_out" else "execution_failed"
    )
    with engine.begin() as connection:
        if reconnected:
            # 재연결 펄스와 종료 결과를 함께 커밋해 재생 시 순번 누락 및 중복 확정 방지
            pulse = RuntimeEvent(run_id=run.run_id, attempt_id=run.attempt_id, seq=run.last_seq + 1, kind="progress")
            if not append_runtime_event(connection, pulse, lease_token=task.lease_token):
                raise TaskLeaseLostError("재연결한 런타임의 작업 임대가 유효하지 않습니다.")
            run = run.model_copy(update={"last_seq": pulse.seq})
        persist_runtime_terminal(
            connection, task, run, status=result.status, error_code=error_code, quota_reset_at=result.quota_reset_at,
        )
        status = persist_command_outcome(
            connection, task, role_id=role_id, plan=None,
            result=result.summary if error_code is None else None, error_code=error_code, retryable=False,
            runtime_run=run,
            qa_result=qa_result,
        )
    log_event("task_outcome", worker="unified", task_id=task.task_id, role_id=role_id, operation=run.runtime,
              status=status, error_code=error_code)
    if result.error_code == "subscription_limit" or readiness_failed:
        log_event(
            "runtime_quota_blocked" if result.error_code == "subscription_limit" else "runtime_readiness_blocked",
            worker="unified", task_id=task.task_id, role_id=role_id, operation=run.runtime,
            runtime_run_id=run.run_id, attempt=run.attempt_number,
            status="preflight" if readiness_failed else "execution", error_code=error_code,
            quota_reset_at=result.quota_reset_at if result.error_code == "subscription_limit" else None,
        )
    return task.task_id, status


def _execute_subscription(
    task: ClaimedCommandTask, role_id: str, run: RuntimeRun, profile: RuntimeProfile, workspace: RuntimeWorkspace,
    runner: SubscriptionRunner | None, choice: RuntimeCommandChoice | None, scope: RunnerReadScope | None,
) -> tuple[str, CommandExecutionStatus]:
    """구독 준비 실패를 저장하고 승인된 읽기 요청은 한 번만 전송"""
    attempt = RuntimeAttempt(task_id=task.task_id, run_id=run.run_id, attempt_id=run.attempt_id)
    try:
        if runner is None:
            try:
                runtime = profile.runtime
                if runtime not in ("codex_cli", "antigravity_cli"):
                    raise RunnerRequestError("configuration")
                settings = load_runtime_profiles()
                # 새 작업은 접수한 연결을 재검증하고 기존 저장 행은 공급자별 현재 연결을 사용
                if choice is not None and "runner_id" in choice.model_fields_set and (
                    choice.runner_id != active_runner_id(settings, runtime)
                ):
                    raise RunnerRequestError("configuration")
                runner = configured_subscription_runner(runtime, settings=settings)
            except ValueError:
                raise RunnerRequestError("configuration") from None
            if runner is None:
                raise RunnerRequestError("configuration")
        _approval_deadline(task, scope)
        _check_subscription(runner, profile)
        expiry = _approval_deadline(task, scope)
    except RunnerRequestError as error:
        result = RuntimeResult(
            attempt=attempt, status="failed", error_code=error.code, quota_reset_at=error.quota_reset_at,
        )
        return _finish_selected(task, role_id, run, result, readiness_failed=True)

    run = _start_attempt(task, run)
    request = RuntimeRequest(
        attempt=attempt, profile=profile, workspace=workspace, instruction=task.instruction,
        permission_profile="read-only", deadline=min(int(time()) + SUBSCRIPTION_TIMEOUT_SECONDS,
                                                    expiry or 253402300799, task.lease_expires_at or 253402300799),
    )
    reconnected = False
    cancel_requested = False
    try:
        with trace_external_request(task.task_id, "agent_server", profile.runtime):
            result = runner.execute(request)
            if result.attempt != attempt or (
                result.status == "completed" and (not (result.summary or "").strip() or result.error_code)
            ):
                raise RunnerRequestError("invalid_response")
            if time() >= request.deadline:
                raise RunnerRequestError("timeout")
    except RunnerRequestError as error:
        recovered = None
        if error.code == "connection" and time() < request.deadline and profile.runtime in ("codex_cli", "antigravity_cli"):
            runtime = profile.runtime
            recovered = recover_runner_response(attempt, request.deadline,
                                                lambda remaining: runner.attempt_status(attempt, runtime, timeout=remaining))
            log_event("runtime_status_retry", worker="unified", task_id=task.task_id, role_id=role_id,
                      operation=runtime, runtime_run_id=run.run_id, attempt=run.attempt_number,
                      status="recovered" if recovered is not None else "unconfirmed", error_code=error.code)
        if recovered is None:
            _stop_subscription(runner, attempt)
            cancel_requested = True
            result = RuntimeResult(attempt=attempt, status="timed_out" if error.code == "timeout" else "failed",
                                   error_code=error.code, quota_reset_at=error.quota_reset_at)
        else:
            result, reconnected = recovered, True

    if not cancel_requested and (result.error_code == "subscription_limit" or result.status == "timed_out"):
        _stop_subscription(runner, attempt)
    if result.error_code == "subscription_limit":
        result = RuntimeResult(attempt=attempt, status="failed", error_code="subscription_limit", quota_reset_at=result.quota_reset_at)
    return _finish_selected(task, role_id, run, result, reconnected=reconnected)


def _execute_mounted_check(claimed: ClaimedRuntimeCommand) -> tuple[str, CommandExecutionStatus]:
    """봉인본 검증 Runner에는 고정 파일 읽기와 현재 작업의 범위만 전달"""
    task, run, scope = claimed.task, claimed.run, claimed.read_scope
    attempt = RuntimeAttempt(task_id=task.task_id, run_id=run.run_id, attempt_id=run.attempt_id)
    reconnected = False
    try:
        if scope is None or scope.snapshot is None or claimed.workspace is None or task.instruction != WORKSPACE_CHECK_INSTRUCTION:
            raise RunnerRequestError("permission_denied")
        snapshot = scope.snapshot
        runner = configured_workspace_runner()
        expiry = _approval_deadline(task, scope)
        request = RuntimeRequest(
            attempt=attempt, profile=claimed.profile, instruction=WORKSPACE_CHECK_INSTRUCTION, workspace=claimed.workspace,
            permission_profile="read-only", deadline=min(int(time()) + WORKSPACE_CHECK_SECONDS,
                                                        expiry or 253402300799, task.lease_expires_at or 253402300799),
            mounted_grant=MountedWorkspaceGrant(
                project_id=snapshot.project_id, repo_id=snapshot.repo_id, installation_id=snapshot.installation_id,
                content_sha256=snapshot.content_sha256, mode=task.permission_mode, approved_until=expiry,
            ),
        )
        run = _start_attempt(task, run)
        try:
            result = runner.execute(request)
        except RunnerRequestError as error:
            if error.code != "connection" or time() >= request.deadline:
                raise
            recovered = recover_runner_response(attempt, request.deadline,
                                                lambda remaining: runner.attempt_status(attempt, timeout=remaining))
            log_event("runtime_status_retry", worker="unified", task_id=task.task_id, role_id=claimed.role.role_id,
                      operation=run.runtime, runtime_run_id=run.run_id, attempt=run.attempt_number,
                      status="recovered" if recovered is not None else "unconfirmed", error_code=error.code)
            if recovered is None:
                raise
            result, reconnected = recovered, True
        if result.attempt != attempt or (result.status == "completed" and (not (result.summary or "").strip() or result.error_code)):
            raise RunnerRequestError("invalid_response")
        if time() >= request.deadline:
            raise RunnerRequestError("timeout")
    except RunnerRequestError as error:
        result = RuntimeResult(attempt=attempt, status="timed_out" if error.code == "timeout" else "failed", error_code=error.code)
    return _finish_selected(task, claimed.role.role_id, run, result, reconnected=reconnected)


def run_runtime_command_task(
    task_id: UUID, *, selection: RuntimeSelection, capability: RuntimeCapability, runner: SubscriptionRunner | None = None,
) -> tuple[str, CommandExecutionStatus] | None:
    """지정 작업의 런타임을 최초 선택하고 기존 한도·Lease에서 한 번만 실행"""
    with engine.connect() as connection:
        target = read_runtime_command_target(connection, str(task_id))
        raw = connection.execute(text("""
            SELECT choice_json FROM task_runtime_choices WHERE task_id = :task_id
        """), {"task_id": str(task_id)}).scalar_one_or_none()
    if target is None:
        return None
    choice = RuntimeCommandChoice.model_validate_json(raw) if raw is not None else None
    claimed = _claim_runtime_command(target, selection=selection, capability=capability, choice=choice)
    return execute_claimed_runtime_command(claimed, runner=runner) if claimed else None


def claim_next_runtime_command(role_id: str) -> ClaimedRuntimeCommand | None:
    """저장된 선택이 있는 역할 명령을 우선순위순으로 점유하고 한도 초과 후보는 건너뜀"""
    recover_expired_runtime(engine, role_id)
    with app_database.engine.connect() as connection:
        rows = connection.execute(text("""
            SELECT task.task_id, command.role_id, task.target_repo_id, task.parent_task_id, choice.choice_json
            FROM task_runtime_choices AS choice
            JOIN tasks AS task USING (task_id)
            JOIN task_commands AS command USING (task_id)
            WHERE task.status = 'queued' AND command.role_id = :role_id
            ORDER BY task.priority DESC, task.created_at, task.task_id
        """), {"role_id": role_id}).all()
    for task_id, role, repo_id, parent_task_id, raw in rows:
        choice = RuntimeCommandChoice.model_validate_json(raw)
        claimed = _claim_runtime_command(
            RuntimeCommandTarget(task_id, role, repo_id, parent_task_id),
            selection=choice.selection, capability=choice.profile.capability, choice=choice,
        )
        if claimed is not None:
            return claimed
    return None


def _claim_runtime_command(
    target: RuntimeCommandTarget, *, selection: RuntimeSelection, capability: RuntimeCapability,
    choice: RuntimeCommandChoice | None,
) -> ClaimedRuntimeCommand | None:
    """접수한 프로젝트·프로필이 다시 승인되는지 검사하고 점유와 실행 예약을 원자적으로 처리"""
    if choice is not None:
        selection, capability = choice.selection, choice.profile.capability
    agents = load_agent_settings()
    role = next((item for item in agents.roles if item.role_id == target.role_id), None)
    if role is None:
        raise AgentSettingsError("작업의 역할을 오피스 설정에서 찾을 수 없습니다.")
    configuration_changed = False
    snapshot = None
    read_scope = None
    try:
        repository = _project_repository(target.repo_id)
        project_id = repository.project_id if repository else None
        if choice is not None and project_id != choice.project_id:
            raise RuntimeProfileError("접수 이후 승인된 프로젝트 설정이 변경됐습니다.")
        settings = load_runtime_profiles() if target.parent_task_id is not None else None
        if target.parent_task_id is not None:
            with engine.connect() as connection:
                snapshot = read_plan_snapshot(connection, target.parent_task_id)
            if snapshot is None or snapshot.project_id != project_id or (
                require_project_snapshot(settings, snapshot.project_id) != snapshot.workspace
            ):
                raise RuntimeProfileError("계획에 고정된 프로젝트 스냅샷이 변경됐습니다.")
        profile, workspace = select_runtime_profile(
            role.role_id, project_id=project_id, capability=capability, selection=selection, settings=settings,
        )
        if repository is not None and workspace is not None:
            read_scope = _runner_read_scope(target.task_id, repository, profile, workspace, choice)
        # 자동 선택도 접수 시 확정하므로 정책 변경으로 다른 모델이나 스냅샷으로 바뀌는 호출 방지
        if choice is not None and (
            (profile.profile_id, profile.runtime, profile.antigravity, workspace) !=
            (choice.profile.profile_id, choice.profile.runtime, choice.profile.antigravity, choice.workspace)
        ):
            raise RuntimeProfileError("접수 이후 런타임 선택 설정이 변경됐습니다.")
    except (ValueError, OSError) as error:
        if choice is None:
            if isinstance(error, ValidationError):
                raise RuntimeProfileError("런타임 선택에 필요한 프로젝트 설정을 확인해 주세요.") from None
            raise
        profile, workspace = choice.profile, choice.workspace
        configuration_changed = True
    scheduler = load_scheduler_settings()
    api = profile if isinstance(profile, ApiRuntimeProfile) else None
    subscription = profile.runtime != "api"
    with engine.begin() as connection:
        task = claim_next_command_task(
            connection, role_id=role.role_id, seat_role=role, runtime_target=target, subscription=subscription,
            model=(
                api.models.primary.execution_key if api else
                f"{SUBSCRIPTION_LEASE_PREFIX}{profile.runtime}" if subscription else "runtime:configuration"
            ),
            max_concurrent_tasks=scheduler.max_concurrent_tasks, max_role_parallel_runs=role.max_parallel_runs,
            max_model_parallel_runs=scheduler.model_limit(api.models.primary) if api else 1,
        )
        if task is None:
            return None
        if (
            not configuration_changed and read_scope is not None and runner_read_requires_approval(task.permission_mode)
            and not runner_read_expiry(connection, task.task_id, read_scope.repo_id, read_scope.description)
        ):
            if choice is None:
                configuration_changed = True
            else:
                if not pause_runner_read(connection, task.task_id, task.lease_token, read_scope.repo_id, read_scope.description):
                    raise TaskLeaseLostError("승인 대기로 전환할 작업 임대가 유효하지 않습니다.")
                return None
        reservation = reserve_runtime_attempt(
            connection, task_id=task.task_id, lease_token=task.lease_token, profile=profile, selection=selection,
        )
        if not reservation.created:
            raise TaskLeaseLostError("이미 예약된 런타임 실행 시도입니다.")

        prerequisites = ()
        qa_evidence = None
        if task.parent_task_id is not None and api is not None:
            qa_evidence = read_review_evidence(connection, task.task_id)
            if qa_evidence is None:
                prerequisites = tuple(read_prerequisite_results(connection, task.task_id, snapshot_parent=task.parent_task_id))
            elif snapshot is None or qa_evidence.snapshot_sha != snapshot.snapshot_sha:
                configuration_changed = True

    return ClaimedRuntimeCommand(task, role, tuple(agents.roles), scheduler, reservation.run, profile, workspace,
                                 configuration_changed, prerequisites, qa_evidence, choice, read_scope)


def _execute_snapshot_qa(
    claimed: ClaimedRuntimeCommand, run: RuntimeRun, profile: ApiRuntimeProfile, evidence: PreparedQaEvidence,
) -> tuple[str, CommandExecutionStatus]:
    """전용 QA 단계는 승인 자료로 Gemini를 한 번 호출하고 판정과 결과를 함께 저장"""
    task = claimed.task
    try:
        with trace_external_request(task.task_id, "gemini", "evaluate_snapshot_qa"):
            review = evaluate_prepared_qa(evidence, profile.models.primary, task_id=task.task_id)
    except LLMProviderError as error:
        code = error.code if error.code in get_args(RuntimeErrorCode) else "execution_failed"
        return _finish_selected(task, claimed.role.role_id, run, RuntimeResult(attempt=run, status="failed", error_code=code))

    summary = "\n".join([review.summary, *(f"- {item.evidence_ref}: {item.description}" for item in review.findings)])
    return _finish_selected(
        task, claimed.role.role_id, run, RuntimeResult(attempt=run, status="completed", summary=summary), qa_result=review,
    )


def execute_claimed_runtime_command(
    claimed: ClaimedRuntimeCommand, *, runner: SubscriptionRunner | None = None,
) -> tuple[str, CommandExecutionStatus]:
    """선택 변경이나 실행 준비 실패를 기록하고 승인된 프로필로만 결과 반영"""
    task, role, run, profile = claimed.task, claimed.role, claimed.run, claimed.profile
    if claimed.configuration_changed:
        result = RuntimeResult(attempt=run, status="failed", error_code="configuration")
        return _finish_selected(task, role.role_id, run, result)
    if isinstance(profile, ApiRuntimeProfile):
        if claimed.qa_evidence is not None and profile.models.primary.provider != "gemini":
            result = RuntimeResult(attempt=run, status="failed", error_code="configuration")
            return _finish_selected(task, role.role_id, run, result)
        error_code = "authentication"
        try:
            key_available = provider_has_key(profile.models.primary.provider)
        except LLMProviderError:
            key_available = False
            error_code = "configuration"
        if not key_available:
            result = RuntimeResult(attempt=run, status="failed", error_code=error_code)
            return _finish_selected(task, role.role_id, run, result)
        started = _start_attempt(task, run)
        if claimed.qa_evidence is not None:
            return _execute_snapshot_qa(claimed, started, profile, claimed.qa_evidence)
        model_runner = TaskModelRunner(task.task_id, task.lease_token, profile.models, claimed.scheduler)
        command = ClaimedCommandExecution(role.role_id, role, claimed.roles, task, claimed.prerequisites, model_runner)
        return execute_claimed_command_task(command, runtime_run=started)

    if profile.runtime == "fixture":
        return _execute_mounted_check(claimed)
    assert claimed.workspace is not None
    return _execute_subscription(task, role.role_id, run, profile, claimed.workspace, runner, claimed.choice, claimed.read_scope)
