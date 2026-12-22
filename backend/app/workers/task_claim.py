"""레인별 만료 임대 복구와 다음 작업 점유를 위한 공통 트랜잭션 모듈"""

from collections.abc import Generator
from contextlib import contextmanager

from sqlalchemy.engine import Connection, Engine

from app.core.operational_log import log_event


@contextmanager
def claim_transaction(engine: Engine, *, worker: str) -> Generator[tuple[Connection, list[str]]]:
    """동일 연결에서 임대 복구와 점유 수행, 커밋된 복구 작업 로그 기록"""
    recovered_task_ids: list[str] = []
    with engine.begin() as connection:
        # 레인 저장소에 같은 연결을 전달해 복구·점유·상태 이력을 함께 반영
        yield connection, recovered_task_ids

    for task_id in recovered_task_ids:
        log_event("task_requeued", worker=worker, task_id=task_id, status="queued", error_code="lease_expired")
