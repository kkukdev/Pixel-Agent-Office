from collections.abc import Callable

from app.integrations.nvidia import LLMProviderError
from app.provider_settings import RoleModels
from app.tasks.scheduler_settings import SchedulerSettings
from app.tasks.task_leases import switch_task_lease_model


class TaskModelRunner:
    """한 작업에 고정된 모델 설정과 예비 모델 전환 상태를 관리한다."""

    def __init__(self, task_id: str, lease_token: str, models: RoleModels, scheduler: SchedulerSettings) -> None:
        self.task_id = task_id
        self.lease_token = lease_token
        self.model = models.primary.model_id
        self.fallback = models.fallback
        self.scheduler = scheduler

    def run[Result](self, complete: Callable[[str], Result]) -> Result:
        try:
            return complete(self.model)
        except LLMProviderError as error:
            # 같은 계정에서 한도에 도달했을 때는 예비 모델로 즉시 추가 요청을 보내지 않는다.
            if self.fallback is None or not error.retryable or error.code == "rate_limit":
                raise
            model = self.fallback.model_id
            limit = self.scheduler.model_max_parallel_runs.get(model, self.scheduler.max_concurrent_tasks)
            if not switch_task_lease_model(self.task_id, lease_token=self.lease_token, model=model, limit=limit):
                raise
            self.model = model
            self.fallback = None

        return complete(self.model)
