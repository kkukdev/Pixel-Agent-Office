"""역할 명령 점유·PM 계획 생성·직접 명령 실행 및 결과 반영 러너 모듈"""

from collections.abc import Sequence
from dataclasses import dataclass
from json import dumps

from pydantic import ValidationError

from app.modules.agents.agent_settings import AgentRole, AgentSettingsError, load_agent_settings
from app.core.database import engine
from app.infrastructure.llm.llm import ChatMessage, LLMProviderError
from app.infrastructure.llm.llm_providers import (
    complete_model_text,
    resolve_llm_timeout_seconds,
    resolve_model_max_tokens,
)
from app.core.operational_log import log_event, trace_external_request
from app.modules.orchestration.handoff_repository import read_plan_snapshot
from app.modules.orchestration.snapshot_qa_repository import read_snapshot_qa
from app.modules.providers.provider_settings import ModelReference, resolve_role_models
from app.modules.runtimes.contracts import RuntimeRun
from app.modules.tasks.command_outcome import CommandExecutionStatus, persist_command_outcome, persist_runtime_terminal
from app.modules.tasks.command_repository import (
    ClaimedCommandTask,
    claim_next_command_task,
    read_prerequisite_results,
    requeue_expired_command_tasks,
)
from app.workers.model_execution import TaskModelRunner
from app.modules.orchestration.plan_repository import TaskPlanRequest
from app.modules.scheduling.research_scheduler import enqueue_due_research_runs
from app.modules.scheduling.scheduler_settings import load_scheduler_settings
from app.workers.task_claim import claim_transaction
from app.workers.task_leases import TASK_LEASE_SECONDS, extend_task_lease
from app.modules.permissions.tool_permissions import ReviewToolPermissionError
from app.modules.research.web_search_pipeline import (
    append_search_sources_markdown,
    run_web_search_pipeline,
)
from app.modules.research.search_trace import serialize_search_trace


PM_PLAN_TIMEOUT_SECONDS = 300.0
COMMAND_TIMEOUT_SECONDS = 300.0
COMMAND_LEASE_RESULT_BUFFER_SECONDS = 120
PM_PLAN_DEFAULT_MAX_TOKENS = 4096
DIRECT_COMMAND_DEFAULT_MAX_TOKENS = 4096

_PM_PLAN_SYSTEM_PROMPT = (
    "단계의 role_id는 제공된 역할 ID 중에서 고르세요. "
    "병렬로 실행 가능한 단계에는 선행 조건을 추가하지 마세요. "
    "선행 결과를 사용하는 단계에는 필요한 모든 단계의 step_key를 depends_on에 넣으세요. "
)


def _strip_markdown_code_fence(response: str) -> str:
    """마크다운 코드 펜스(```json 등)로 감싼 JSON 응답에서 본문만 추출"""
    opening, _, contents = response.partition("\n")
    if opening.lower().strip() in {"```json", "```"} and contents.endswith("```"):
        return contents.removesuffix("```").strip()
    return response


def _build_direct_command_messages(
    role: AgentRole,
    instruction: str,
    prerequisites: Sequence[str],
    *,
    search_prompt_block: str = "",
) -> list[ChatMessage]:
    """직접 실행 역할 명령용 시스템·사용자 대화 메시지 목록 구성"""
    content = instruction
    if prerequisites:
        content = dumps(
            {"instruction": instruction, "prerequisite_results": list(prerequisites)},
            ensure_ascii=False,
        )
    if search_prompt_block:
        content = f"{content}\n\n{search_prompt_block}"
    search_guidance = (
        " <web_search_results> 블록의 최신 웹 검색 결과를 사실 확인과 근거 인용에 적극 활용하세요. "
        "검증된 출처 목록(## 참고 출처)은 시스템이 자동 첨부하므로 URL을 임의로 만들거나 출처 섹션을 중복 작성하지 마세요."
        if search_prompt_block
        else ""
    )
    return [
        {
            "role": "system",
            "content": (
                f"당신의 역할은 {role.label}입니다. 명령 한 건에 한국어 마크다운으로 답하세요. "
                "선행 작업 결과가 있다면 참고 자료로 취급하세요. "
                "제공된 자료 범위에서 답하고 추가 자료가 필요하면 필요한 내용을 알려 주세요. "
                "외부 시스템에 접근하거나 어떤 변경을 실행했다고 말하지 마세요."
                f"{search_guidance}"
            ),
        },
        {"role": "user", "content": content},
    ]


def _ensure_command_lease(task_id: str, lease_token: str, timeout_seconds: float) -> None:
    """모델 호출 제한 시간이 기본 임대 시간 이상일 때 결과 저장 여유분 포함 임대 연장"""
    if timeout_seconds >= TASK_LEASE_SECONDS:
        extend_task_lease(
            task_id,
            lease_token=lease_token,
            minimum_seconds=int(timeout_seconds) + COMMAND_LEASE_RESULT_BUFFER_SECONDS,
        )


def _generate_plan(
    instruction: str,
    roles: Sequence[AgentRole],
    model: ModelReference,
    *,
    task_id: str,
    lease_token: str,
    automatic_runtime: bool = False,
    snapshot_qa: bool = False,
) -> TaskPlanRequest:
    """PM 모델 응답 JSON을 검증된 하위 작업 계획(`TaskPlanRequest`)으로 변환

    Raises:
        LLMProviderError: 위임 가능 역할 부재, JSON 스키마 위반 또는 미허용 역할 포함 시 발생
    """
    available_roles = {
        role.role_id: role.label
        for role in roles
        if role.role_id != "pm" and role.max_parallel_runs > 0
    }
    if not available_roles:
        raise LLMProviderError("no_plan_roles", "PM이 하위 작업을 맡길 수 있는 역할이 없습니다.")

    timeout_seconds = resolve_llm_timeout_seconds(model.provider, default=PM_PLAN_TIMEOUT_SECONDS)
    max_tokens = resolve_model_max_tokens(
        model.provider, model.max_tokens, default=PM_PLAN_DEFAULT_MAX_TOKENS
    )
    _ensure_command_lease(task_id, lease_token, timeout_seconds)

    fields = "step_key, role_id, instruction, depends_on"
    scope = "각 단계는 문서 작성·제공 자료 분석 등 텍스트 답변으로 수행할 수 있어야 합니다. "
    example = {"step_key": "outline", "role_id": "planner", "instruction": "개요 작성", "depends_on": []}
    if automatic_runtime:
        fields += ", capability"
        example["capability"] = "text"
        scope = (
            "제공 자료만 쓰면 capability는 text, 승인된 스냅샷 읽기가 필요한 경우에만 workspace_read입니다. "
            "파일 생성·수정이나 명령 실행은 계획하지 마세요. "
        )
    if snapshot_qa:
        scope += "QA는 서버에서 별도로 진행합니다. 모든 단계의 결과가 모이는 최종 산출물 단계 하나를 계획하세요. "
    system_prompt = (
        "당신은 PM입니다. 사용자 목표를 필요한 단계만 포함하는 계획으로 나누세요. "
        f"{scope}{_PM_PLAN_SYSTEM_PROMPT}JSON 객체 하나로 답하고 각 단계에는 {fields}만 넣으세요. "
        f"형식은 {dumps({'steps': [example]}, ensure_ascii=False)}입니다."
    )

    with trace_external_request(
        task_id,
        model.provider,
        "generate_pm_plan",
        provider=model.provider,
        model_id=model.model_id,
    ):
        response = complete_model_text(
            model.provider, model.model_id,
            messages=[
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": dumps({"instruction": instruction, "available_roles": available_roles}, ensure_ascii=False),
                },
            ],
            max_tokens=max_tokens, direct=True, timeout_seconds=timeout_seconds, task_id=task_id,
        )
    cleaned_response = _strip_markdown_code_fence(response)

    try:
        plan = TaskPlanRequest.model_validate_json(cleaned_response)
    except ValidationError:
        raise LLMProviderError("invalid_plan", "PM 응답을 유효한 하위 작업 계획으로 해석할 수 없습니다.") from None

    if any(step.role_id not in available_roles for step in plan.steps):
        raise LLMProviderError("invalid_plan", "PM 계획에 실행할 수 없는 역할이 포함됐습니다.")
    return plan


@dataclass(frozen=True)
class ClaimedCommandExecution:
    """병렬 워커 스레드로 전달할 점유된 역할 명령 실행 컨텍스트"""

    role_id: str
    role: AgentRole
    roles: tuple[AgentRole, ...]
    task: ClaimedCommandTask
    prerequisites: tuple[str, ...]
    model_runner: TaskModelRunner
    automatic_plan: bool = False
    snapshot_qa: bool = False


def claim_next_command_execution(
    *,
    role_id: str,
    model: str | None = None,
) -> ClaimedCommandExecution | None:
    """정기 리서치 등록 및 만료 임대 복구 후 지정 역할의 대기 명령 1건 원자적 점유"""
    scheduler = load_scheduler_settings()
    agents = load_agent_settings()
    role = next((item for item in agents.roles if item.role_id == role_id), None)
    if role is None:
        raise AgentSettingsError("오피스에 설정된 역할 ID를 지정해 주세요.")
    models = resolve_role_models(role_id, model)
    primary_model = models.primary
    worker = f"command:{role_id}"

    # researcher 역할 폴링 시점에 실행 시각이 도래한 정기 리서치 회차를 대기열에 자동 등록
    if role_id == "researcher":
        enqueue_due_research_runs()

    with claim_transaction(engine, worker=worker) as (connection, recovered_task_ids):
        requeue_expired_command_tasks(connection, role_id, recovered_task_ids=recovered_task_ids)
        task = claim_next_command_task(
            connection,
            role_id=role_id,
            model=primary_model.execution_key,
            max_concurrent_tasks=scheduler.max_concurrent_tasks,
            max_role_parallel_runs=role.max_parallel_runs,
            max_model_parallel_runs=scheduler.model_limit(primary_model),
            seat_role=role,
        )
        prerequisites = (
            tuple(read_prerequisite_results(connection, task.task_id))
            if task and task.parent_task_id
            else ()
        )
        automatic_plan = bool(task and task.routing_mode == "orchestrated" and read_plan_snapshot(connection, task.task_id))
        snapshot_qa = bool(automatic_plan and task and read_snapshot_qa(connection, task.task_id))

    if task is None:
        return None

    model_runner = TaskModelRunner(task.task_id, task.lease_token, models, scheduler)
    return ClaimedCommandExecution(
        role_id=role_id,
        role=role,
        roles=tuple(agents.roles),
        task=task,
        prerequisites=prerequisites,
        model_runner=model_runner,
        automatic_plan=automatic_plan,
        snapshot_qa=snapshot_qa,
    )


def execute_claimed_command_task(
    claimed: ClaimedCommandExecution,
    *,
    runtime_run: RuntimeRun | None = None,
) -> tuple[str, CommandExecutionStatus]:
    """점유된 역할 명령 1건의 PM 계획 수립 또는 직접 응답 생성·저장 수행"""
    task = claimed.task
    role_id = claimed.role_id
    role = claimed.role
    worker = f"command:{role_id}"
    log_event(
        "task_claimed",
        worker=worker,
        task_id=task.task_id,
        role_id=role_id,
        provider=claimed.model_runner.model.provider,
        model_id=claimed.model_runner.model.model_id,
        operation=task.routing_mode,
        status="running",
    )

    plan = None
    result = None
    error_code = None
    retryable = False
    search_trace_json = None
    try:
        if task.routing_mode == "orchestrated":
            plan = claimed.model_runner.run(lambda selected: _generate_plan(
                task.instruction, claimed.roles, selected,
                task_id=task.task_id, lease_token=task.lease_token, automatic_runtime=claimed.automatic_plan,
                snapshot_qa=claimed.snapshot_qa,
            ))
        else:
            search_outcome = run_web_search_pipeline(
                task_id=task.task_id,
                lease_token=task.lease_token,
                role_id=role_id,
                role_label=role.label,
                permission_mode=task.permission_mode,
                requested_mode=task.web_search_mode,
                model_runner=claimed.model_runner,
                context_kind="command",
                context_text=task.instruction,
                prerequisites=claimed.prerequisites,
            )
            search_trace_json = serialize_search_trace(search_outcome.trace)
            messages = _build_direct_command_messages(
                role,
                task.instruction,
                claimed.prerequisites,
                search_prompt_block=search_outcome.prompt_block,
            )

            def run_direct_command(selected: ModelReference) -> str:
                """선택된 모델의 제한 시간·토큰 한도를 적용해 직접 명령 응답 생성"""
                timeout_seconds = resolve_llm_timeout_seconds(
                    selected.provider, default=COMMAND_TIMEOUT_SECONDS
                )
                max_tokens = resolve_model_max_tokens(
                    selected.provider, selected.max_tokens, default=DIRECT_COMMAND_DEFAULT_MAX_TOKENS
                )
                _ensure_command_lease(task.task_id, task.lease_token, timeout_seconds)
                with trace_external_request(
                    task.task_id,
                    selected.provider,
                    "generate_direct_command",
                    provider=selected.provider,
                    model_id=selected.model_id,
                ):
                    return complete_model_text(
                        selected.provider, selected.model_id, messages,
                        max_tokens=max_tokens, timeout_seconds=timeout_seconds, task_id=task.task_id,
                    )

            raw_result = claimed.model_runner.run(run_direct_command)
            result = append_search_sources_markdown(raw_result, search_outcome.sources_markdown)
    except ReviewToolPermissionError:
        error_code = "permission_denied"
    except LLMProviderError as error:
        error_code = error.code
        retryable = error.retryable
    except Exception as error:
        error_code = "command_execution_failed"
        log_event("task_error", worker=worker, task_id=task.task_id, error_code=error_code, error_type=type(error).__name__)

    # 외부 모델 호출이 끝난 뒤 결과와 후속 상태를 한 트랜잭션에 반영
    with engine.begin() as connection:
        if runtime_run is not None:
            persist_runtime_terminal(
                connection, task, runtime_run,
                status="completed" if error_code is None else "failed", error_code=error_code,
            )
        status = persist_command_outcome(
            connection,
            task,
            role_id=role_id,
            plan=plan,
            result=result,
            error_code=error_code,
            retryable=retryable,
            search_trace_json=search_trace_json,
            runtime_run=runtime_run,
        )
    if plan is not None and status == "waiting_children":
        log_event(
            "pm_plan_created",
            worker=worker,
            task_id=task.task_id,
            role_id="pm",
            provider=claimed.model_runner.model.provider,
            model_id=claimed.model_runner.model.model_id,
            status="waiting_children",
        )
    if plan is not None and status == "failed":
        error_code = "invalid_plan"
    log_event(
        "task_outcome",
        worker=worker,
        task_id=task.task_id,
        role_id=role_id,
        provider=claimed.model_runner.model.provider,
        model_id=claimed.model_runner.model.model_id,
        status=status,
        error_code=error_code,
    )
    return task.task_id, status


def run_next_command_task(
    *,
    role_id: str,
    model: str | None = None,
) -> tuple[str, CommandExecutionStatus] | None:
    """지정 역할의 다음 대기 명령 1건 점유·실행 및 결과 반환"""
    claimed = claim_next_command_execution(role_id=role_id, model=model)
    if claimed is None:
        return None

    return execute_claimed_command_task(claimed)
