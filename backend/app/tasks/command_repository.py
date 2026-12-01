from dataclasses import dataclass
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.tasks.task_history import record_task_status_change
from app.tasks.task_leases import RUN_SLOT_AVAILABLE, TASK_LEASE_SECONDS


@dataclass(frozen=True)
class ClaimedCommandTask:
    task_id: str
    lease_token: str
    instruction: str


def claim_next_command_task(
    connection: Connection,
    *,
    role_id: str,
    model: str,
    max_concurrent_tasks: int,
    max_role_parallel_runs: int,
    max_model_parallel_runs: int | None,
) -> ClaimedCommandTask | None:
    """지정한 역할에 속한 독립 명령을 공통 실행 한도 안에서 한 건 점유한다."""
    lease_token = str(uuid4())
    row = connection.execute(
        text(f"""
            UPDATE tasks
            SET status = 'running',
                lease_token = :lease_token,
                lease_expires_at = unixepoch() + :lease_seconds,
                lease_model = :model
            WHERE task_id = (
                SELECT candidate.task_id
                FROM tasks AS candidate
                JOIN task_commands AS command ON command.task_id = candidate.task_id
                WHERE candidate.status = 'queued'
                    AND candidate.parent_task_id IS NULL
                    AND command.routing_mode = 'direct'
                    AND command.role_id = :role_id
                ORDER BY candidate.priority DESC, candidate.created_at, candidate.task_id
                LIMIT 1
            )
                AND status = 'queued'
                AND ({RUN_SLOT_AVAILABLE})
            RETURNING task_id, (
                SELECT instruction FROM task_commands WHERE task_id = tasks.task_id
            ) AS instruction
        """),
        {
            "lease_token": lease_token,
            "lease_seconds": TASK_LEASE_SECONDS,
            "role_id": role_id,
            "model": model,
            "max_concurrent_tasks": max_concurrent_tasks,
            "max_role_parallel_runs": max_role_parallel_runs,
            "max_model_parallel_runs": max_model_parallel_runs,
        },
    ).mappings().one_or_none()
    if row is None:
        return None

    record_task_status_change(connection, row["task_id"], "queued", "running")
    return ClaimedCommandTask(
        task_id=row["task_id"],
        lease_token=lease_token,
        instruction=row["instruction"],
    )


def requeue_expired_command_tasks(connection: Connection, role_id: str) -> None:
    """지정한 역할의 만료된 독립 명령을 대기열로 되돌린다."""
    task_ids = connection.execute(
        text("""
            UPDATE tasks
            SET status = 'queued',
                lease_token = NULL,
                lease_expires_at = NULL,
                lease_model = NULL
            WHERE status = 'running'
                AND lease_expires_at <= unixepoch()
                AND parent_task_id IS NULL
                AND EXISTS (
                    SELECT 1 FROM task_commands
                    WHERE task_id = tasks.task_id AND routing_mode = 'direct' AND role_id = :role_id
                )
            RETURNING task_id
        """),
        {"role_id": role_id},
    ).scalars().all()
    for task_id in task_ids:
        record_task_status_change(connection, task_id, "running", "queued")
