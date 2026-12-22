"""작업 큐별 대기·실행 건수 및 실행 임대 상태 조회 라우터 모듈"""

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.modules.auth.github_auth import require_github_session
from app.core.database import engine
from app.modules.scheduling.scheduler_settings import SchedulerSettingsError, load_scheduler_settings


operations_router = APIRouter(prefix="/api/operations", dependencies=[Depends(require_github_session)])


class QueueStatus(BaseModel):
    """큐별 상태 집계 및 실행 임대 현황 응답 모델"""

    queue: str
    counts: dict[str, int] = Field(default_factory=dict)
    active_leases: int = 0
    expired_leases: int = 0


class OperationsStatus(BaseModel):
    """전역 동시 실행 한도와 전체 큐 운영 상태 응답 모델"""

    max_concurrent_tasks: int
    queues: list[QueueStatus]


@operations_router.get("/status", summary="작업 큐와 실행 임대 상태 조회")
def read_operations_status(response: Response) -> OperationsStatus:
    """공유 DB에서 큐별 작업 상태 집계와 유효·만료 임대 수 조회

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
    return OperationsStatus(max_concurrent_tasks=scheduler.max_concurrent_tasks, queues=list(queues.values()))
