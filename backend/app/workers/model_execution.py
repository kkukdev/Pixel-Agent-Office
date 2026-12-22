"""작업 임대 단위 LLM 주 모델 실행 및 예비 모델 자동 폴백 관리 모듈"""

from collections.abc import Callable

from app.infrastructure.llm.llm import LLMProviderError
from app.infrastructure.llm.llm_providers import provider_has_key
from app.core.operational_log import log_event
from app.modules.providers.provider_settings import ModelReference, RoleModels
from app.modules.scheduling.scheduler_settings import SchedulerSettings
from app.workers.task_leases import switch_task_lease_model


class TaskModelRunner:
    """단일 작업에 고정된 모델 설정과 예비 모델 전환 상태 관리"""

    def __init__(self, task_id: str, lease_token: str, models: RoleModels, scheduler: SchedulerSettings) -> None:
        """작업 모델 실행기 초기화

        Args:
            task_id: 실행 대상 작업 ID
            lease_token: 현재 작업 임대의 유효성 검증 토큰
            models: 역할에 지정된 주 모델 및 예비 모델 설정
            scheduler: 예비 모델 전환 시 한도 검증에 사용할 스케줄러 설정
        """
        self.task_id = task_id
        self.lease_token = lease_token
        self.model = models.primary
        self.fallback = models.fallback
        self.scheduler = scheduler

    def run[Result](self, complete: Callable[[ModelReference], Result]) -> Result:
        """현재 모델로 콜백 실행 및 재시도 가능 오류 시 예비 모델 전환 후 재실행

        Args:
            complete: 선택된 모델 참조를 받아 LLM 호출을 수행하는 콜백

        Returns:
            콜백이 반환한 실행 결과

        Raises:
            LLMProviderError: 폴백 불가·rate_limit·한도 초과 또는 예비 모델 호출 실패 시 발생
        """
        try:
            return complete(self.model)
        except LLMProviderError as error:
            # 429(rate_limit)는 기존 처리 흐름을 유지하고, 키가 설정된 예비 모델만 전환 대상 허용
            if self.fallback is None or not error.retryable or error.code == "rate_limit":
                raise
            model = self.fallback
            if not provider_has_key(model.provider):
                log_event(
                    "model_fallback_skipped",
                    task_id=self.task_id,
                    provider=model.provider,
                    model_id=model.model_id,
                    error_code=error.code,
                    status="missing_provider_key",
                )
                raise
            limit = self.scheduler.model_limit(model)
            # 예비 모델의 동시 실행 한도 내에서 DB 임대 모델을 원자적으로 전환
            if not switch_task_lease_model(
                self.task_id, lease_token=self.lease_token, model=model.execution_key,
                limit=limit if limit is not None else self.scheduler.max_concurrent_tasks,
            ):
                log_event(
                    "model_fallback_skipped",
                    task_id=self.task_id,
                    provider=model.provider,
                    model_id=model.model_id,
                    error_code=error.code,
                    status="limit_reached",
                )
                raise
            log_event(
                "model_fallback_switched",
                task_id=self.task_id,
                provider=model.provider,
                model_id=model.model_id,
                error_code=error.code,
                status="switched",
            )
            self.model = model
            self.fallback = None

        return complete(self.model)
