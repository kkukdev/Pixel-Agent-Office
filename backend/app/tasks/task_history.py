from sqlalchemy import text
from sqlalchemy.engine import Connection


def record_task_status_change(
    connection: Connection,
    task_id: str,
    previous_status: str,
    status: str,
) -> None:
    """작업 상태를 바꾼 트랜잭션에 상태 변경 이력을 기록한다."""
    connection.execute(
        text("""
            INSERT INTO task_status_history (task_id, previous_status, status)
            VALUES (:task_id, :previous_status, :status)
        """),
        {"task_id": task_id, "previous_status": previous_status, "status": status},
    )
