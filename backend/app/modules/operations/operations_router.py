"""작업 큐·실행 임대·구독 한도 및 예약 재시도 운영 상태 조회"""

from time import time

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError

from app.core.database import engine
from app.modules.auth.github_auth import require_github_session
from app.modules.runtimes.contracts import RuntimeErrorCode, RuntimeStatus, SubscriptionKind
from app.modules.runtimes.runtime_repository import last_subscription_attempt, last_subscription_limit
from app.modules.scheduling.scheduler_settings import SchedulerSettingsError, load_scheduler_settings


operations_router = APIRouter(prefix="/api/operations", dependencies=[Depends(require_github_session)])


class QueueStatus(BaseModel):
    """큐별 상태 집계 및 실행 임대 현황 응답 모델"""

    queue: str
    counts: dict[str, int] = Field(default_factory=dict)
    active_leases: int = 0
    expired_leases: int = 0


class SubscriptionOperationsStatus(BaseModel):
    """공급자 종류별 최근 실행 상태와 공유 한도의 갱신 대기 현황"""

    runtime: SubscriptionKind
    last_status: RuntimeStatus | None = None
    last_error_code: RuntimeErrorCode | None = None
    last_updated_at: int | None = None
    quota_observed_at: int | None = None
    quota_reset_at: int | None = None
    waiting_for_quota_reset: bool = False


class ResearchRetryStatus(BaseModel):
    """예약 리서치 재시도 대기 수와 가장 빠른 실행 가능 시각"""

    waiting: int
    next_retry_at: int | None = None


class OperationsStatus(BaseModel):
    """전역 동시 실행 한도, 대기열 및 런타임 운영 상태 응답"""

    max_concurrent_tasks: int
    queues: list[QueueStatus]
    subscriptions: list[SubscriptionOperationsStatus]
    research_retry: ResearchRetryStatus


def _subscription_operations_status(connection: Connection, runtime: SubscriptionKind) -> SubscriptionOperationsStatus:
    """작업·계정 식별자를 제외한 최근 실행 및 공유 한도 기록 구성"""
    attempt = last_subscription_attempt(connection, runtime)
    limit = last_subscription_limit(connection, runtime)
    return SubscriptionOperationsStatus(
        runtime=runtime,
        last_status=attempt.status if attempt else None,
        last_error_code=attempt.error_code if attempt else None,
        last_updated_at=attempt.updated_at if attempt else None,
        quota_observed_at=limit.observed_at if limit else None,
        quota_reset_at=limit.reset_at if limit else None,
        waiting_for_quota_reset=limit.waiting_for_reset(time()) if limit else False,
    )


@operations_router.get("/status", summary="작업 큐·실행 임대·런타임 운영 상태 조회")
def read_operations_status(response: Response) -> OperationsStatus:
    """공유 DB의 큐별 집계와 구독 한도·예약 재시도 상태 조회

    Args:
        response: 캐시 금지 헤더를 설정할 FastAPI 응답 객체

    Returns:
        전역 한도와 큐별 집계 목록을 담은 `OperationsStatus`

    Raises:
        HTTPException: DB 조회 오류 또는 스케줄러 설정 오류 시 `503`
    """
    try:
        scheduler = load_scheduler_settings()
        with engine.connect() as connection:
            rows = connection.execute(text("""
                SELECT CASE
                           WHEN github_review_runs.task_id IS NOT NULL THEN 'review'
                           WHEN task_commands.task_id IS NOT NULL THEN 'command:' || task_commands.role_id
                           ELSE 'unassigned'
                       END AS queue,
                       tasks.status,
                       COUNT(*) AS total,
                       COUNT(*) FILTER (WHERE tasks.status = 'running' AND tasks.lease_token IS NOT NULL
                           AND tasks.lease_expires_at > unixepoch()) AS active_leases,
                       COUNT(*) FILTER (WHERE tasks.status = 'running' AND tasks.lease_token IS NOT NULL
                           AND tasks.lease_expires_at <= unixepoch()) AS expired_leases
                FROM tasks
                LEFT JOIN github_review_runs USING (task_id)
                LEFT JOIN task_commands USING (task_id)
                GROUP BY queue, tasks.status
                ORDER BY queue, tasks.status
            """)).all()
            subscriptions = [_subscription_operations_status(connection, runtime) for runtime in ("codex_cli", "antigravity_cli")]
            retry = connection.execute(text("""
                SELECT COUNT(*) AS waiting, MIN(research_schedule_runs.next_retry_at) AS next_retry_at
                FROM research_schedule_runs JOIN tasks USING (task_id)
                WHERE tasks.status = 'waiting_retry'
            """)).mappings().one()
    except (SQLAlchemyError, SchedulerSettingsError):
        raise HTTPException(status_code=503, detail="운영 상태를 조회할 수 없습니다.") from None

    queues: dict[str, QueueStatus] = {}
    for row in rows:
        if row.queue not in queues:
            queues[row.queue] = QueueStatus(queue=row.queue)
        queue = queues[row.queue]
        queue.counts[row.status] = row.total
        queue.active_leases += row.active_leases
        queue.expired_leases += row.expired_leases

    response.headers["Cache-Control"] = "no-store"
    return OperationsStatus(max_concurrent_tasks=scheduler.max_concurrent_tasks, queues=list(queues.values()),
                            subscriptions=subscriptions, research_retry=ResearchRetryStatus.model_validate(retry))
