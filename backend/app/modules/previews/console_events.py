"""원문을 저장하지 않는 Preview 상태·진단 이벤트와 재생 커서"""

from typing import Literal

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.modules.runtimes.contracts import RuntimeContract


Status = Literal["queued", "building", "checking", "ready", "stopping", "stopped", "expired", "build_failed", "health_failed"]
Diagnostic = Literal["isolation", "input", "vite", "build_timeout", "output", "container_start",
                     "container_exit", "identity", "http_timeout", "http_unavailable"]
BUILD_DIAGNOSTICS = {"isolation", "input", "vite", "build_timeout", "output", "container_start", "container_exit", "identity"}
HEALTH_DIAGNOSTICS = {"container_exit", "identity", "http_timeout", "http_unavailable"}
BATCH_SIZE = 16


class ConsoleEvent(RuntimeContract):
    """승인 실행에 속한 단일 단계와 허용 목록 진단"""

    seq: int
    status: Status
    diagnostic: Diagnostic | None
    observed_at: int


def append_event(connection: Connection, run_id: str, status: Status, observed_at: int, diagnostic: Diagnostic | None = None) -> None:
    """상태 전이와 같은 트랜잭션에 고정값만 기록"""
    connection.execute(text("""
        INSERT INTO preview_console_events (run_id, status, diagnostic, observed_at)
        VALUES (:run, :status, :code, :at)
    """), {"run": run_id, "status": status, "code": diagnostic, "at": observed_at})


def read_events(connection: Connection, run_id: str, after: int) -> list[ConsoleEvent]:
    """커서 이후 같은 실행의 이벤트를 제한된 단위로 재생"""
    rows = connection.execute(text("""
        SELECT seq, status, diagnostic, observed_at FROM preview_console_events
        WHERE run_id = :run AND seq > :after ORDER BY seq LIMIT :limit
    """), {"run": run_id, "after": after, "limit": BATCH_SIZE}).mappings()
    return [ConsoleEvent.model_validate(dict(row)) for row in rows]
