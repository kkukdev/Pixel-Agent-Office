from collections.abc import Callable

from app.integrations.llm import LLMProviderError
from app.integrations.llm_providers import provider_has_key
from app.provider_settings import ModelReference, RoleModels
from app.tasks.scheduler_settings import SchedulerSettings
from app.tasks.task_leases import switch_task_lease_model


class TaskModelRunner:
    """한 작업에 고정된 모델 설정과 예비 모델 전환 상태를 관리한다."""

    def __init__(self, task_id: str, lease_token: str, models: RoleModels, scheduler: SchedulerSettings) -> None:
        self.task_id = task_id
        self.lease_token = lease_token
        self.model = models.primary
        self.fallback = models.fallback
        self.scheduler = scheduler

    def run[Result](self, complete: Callable[[ModelReference], Result]) -> Result:
        try:
            return complete(self.model)
        except LLMProviderError as error:
            # 429의 기존 처리 흐름을 유지하고, 키를 연결한 예비 모델만 선택한다.
            if self.fallback is None or not error.retryable or error.code == "rate_limit":
                raise
            model = self.fallback
            if not provider_has_key(model.provider):
                raise
            limit = self.scheduler.model_limit(model)
            if not switch_task_lease_model(
                self.task_id, lease_token=self.lease_token, model=model.execution_key,
                limit=limit if limit is not None else self.scheduler.max_concurrent_tasks,
            ):
                raise
            self.model = model
            self.fallback = None

        return complete(self.model)
