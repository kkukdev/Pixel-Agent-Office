"""작업 상태 전이 이력 기록 헬퍼 모듈"""

from sqlalchemy import text
from sqlalchemy.engine import Connection


def record_task_status_change(
    connection: Connection,
    task_id: str,
    previous_status: str,
    status: str,
) -> None:
    """작업 상태를 변경한 동일 트랜잭션에 상태 전이 이력 행 삽입"""
    connection.execute(
        text("""
            INSERT INTO task_status_history (task_id, previous_status, status)
            VALUES (:task_id, :previous_status, :status)
        """),
        {"task_id": task_id, "previous_status": previous_status, "status": status},
    )
