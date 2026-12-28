"""유효한 작업 Lease에 연결된 런타임 실행·이벤트의 원자적 저장 및 재생"""

from dataclasses import dataclass
from hashlib import sha256
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.engine import Connection, RowMapping

from app.modules.runtimes.contracts import (
    RuntimeEvent, RuntimeKind, RuntimeProfile, RuntimeRun, RuntimeSelection, SubscriptionKind, SubscriptionLimitObservation,
)
from app.workers.task_leases import TaskLeaseLostError


RUN_COLUMNS = (
    "run_id, task_id, attempt_id, attempt_number, profile_id, runtime, selection_mode, "
    "status, last_seq, error_code, quota_reset_at"
)


@dataclass(frozen=True)
class RuntimeReservation:
    """조회한 실행과 현재 Lease에서 새 시도가 예약됐는지 여부"""

    run: RuntimeRun
    created: bool


@dataclass(frozen=True)
class ExpiredRuntimeAttempt:
    """만료된 작업 임대와 아직 종료되지 않은 실행 스냅샷"""

    run: RuntimeRun
    lease_token: str
    parent_task_id: str | None
    choice_json: str | None


def _insert_event(connection: Connection, event: RuntimeEvent) -> None:
    """이미 확보한 순번과 런타임 스냅샷을 같은 트랜잭션에 추가"""
    connection.execute(text("""
        INSERT INTO runtime_events (run_id, seq, attempt_id, kind, error_code)
        VALUES (:run_id, :seq, :attempt_id, :kind, :error_code)
    """), event.model_dump())


def reserve_runtime_attempt(
    connection: Connection, *, task_id: str, lease_token: str, profile: RuntimeProfile, selection: RuntimeSelection,
) -> RuntimeReservation:
    """작업당 논리 실행을 유지하고 유효한 새 Lease에서만 다음 시도와 이벤트 순번 예약"""
    if selection.mode == "manual" and selection.profile_id != profile.profile_id:
        raise ValueError("선택한 프로필과 예약할 프로필이 다릅니다.")
    if selection.mode == "legacy" and profile.runtime != "api":
        raise ValueError("기존 명령은 API 런타임 프로필을 사용해야 합니다.")

    params = {
        "task_id": task_id,
        "lease_token": lease_token,
        "lease_binding": sha256(lease_token.encode("utf-8")).hexdigest(),
        "run_id": str(uuid4()),
        "attempt_id": str(uuid4()),
        "profile_id": profile.profile_id,
        "runtime": profile.runtime,
        "selection_mode": selection.mode,
    }
    # 현재 작업 Lease를 확인하는 쓰기 문장 하나로 재전송과 새 시도를 구분
    row = connection.execute(text(f"""
        INSERT INTO runtime_runs (
            run_id, task_id, attempt_id, attempt_number, lease_binding,
            profile_id, runtime, selection_mode, status, last_seq
        )
        SELECT :run_id, task_id, :attempt_id, 1, :lease_binding,
               :profile_id, :runtime, :selection_mode, 'reserved', 1
        FROM tasks
        WHERE task_id = :task_id AND status = 'running'
            AND lease_token = :lease_token AND lease_expires_at > unixepoch()
        ON CONFLICT (task_id) DO UPDATE SET
            attempt_id = excluded.attempt_id,
            attempt_number = runtime_runs.attempt_number + 1,
            lease_binding = excluded.lease_binding,
            profile_id = excluded.profile_id,
            runtime = excluded.runtime,
            selection_mode = excluded.selection_mode,
            status = 'reserved',
            last_seq = runtime_runs.last_seq + 1,
            error_code = NULL,
            quota_reset_at = NULL,
            updated_at = unixepoch()
        WHERE runtime_runs.lease_binding != excluded.lease_binding
        RETURNING {RUN_COLUMNS}
    """), params).mappings().one_or_none()
    if row is not None:
        run = RuntimeRun.model_validate(dict(row))
        _insert_event(connection, RuntimeEvent(
            run_id=run.run_id, attempt_id=run.attempt_id, seq=run.last_seq, kind="reserved",
        ))
        return RuntimeReservation(run, created=True)

    # 같은 Lease로 돌아온 요청에는 새 외부 호출을 허용하지 않고 최초 프로필과 시도를 반환
    previous = connection.execute(text(f"""
        SELECT {RUN_COLUMNS} FROM runtime_runs
        WHERE task_id = :task_id AND lease_binding = :lease_binding
            AND EXISTS (
                SELECT 1 FROM tasks WHERE task_id = :task_id AND status = 'running'
                    AND lease_token = :lease_token AND lease_expires_at > unixepoch()
            )
    """), params).mappings().one_or_none()
    if previous is None:
        raise TaskLeaseLostError("런타임 실행을 예약할 유효한 작업 임대가 없습니다.")
    return RuntimeReservation(RuntimeRun.model_validate(dict(previous)), created=False)


def append_runtime_event(
    connection: Connection, event: RuntimeEvent, *, lease_token: str, quota_reset_at: int | None = None,
) -> bool:
    """유효한 현재 시도의 다음 이벤트만 반영하고 중복·순서 역전·종료 후 변경을 거절"""
    if event.kind == "reserved":
        raise ValueError("예약 이벤트는 실행 시도를 예약할 때만 저장할 수 있습니다.")

    # 이벤트 저장과 런타임 상태 갱신을 같은 트랜잭션에 두고 기존 작업 상태는 변경하지 않음
    row = connection.execute(text("""
        UPDATE runtime_runs
        SET status = :next_status, last_seq = :seq, error_code = :error_code,
            quota_reset_at = :quota_reset_at, updated_at = unixepoch()
        WHERE run_id = :run_id AND attempt_id = :attempt_id
            AND lease_binding = :lease_binding AND last_seq = :seq - 1
            AND (status = :previous_status OR (:allow_reserved AND status = 'reserved'))
            AND EXISTS (
                SELECT 1 FROM tasks
                WHERE tasks.task_id = runtime_runs.task_id AND tasks.status = 'running'
                    AND tasks.lease_token = :lease_token AND tasks.lease_expires_at > unixepoch()
            )
        RETURNING run_id
    """), {
        "run_id": event.run_id,
        "attempt_id": event.attempt_id,
        "seq": event.seq,
        "error_code": event.error_code,
        "quota_reset_at": quota_reset_at if event.error_code == "subscription_limit" else None,
        "next_status": "running" if event.kind in ("started", "progress") else event.kind,
        "previous_status": "reserved" if event.kind == "started" else "running",
        "allow_reserved": event.kind in ("failed", "cancelled", "timed_out"),
        "lease_token": lease_token,
        "lease_binding": sha256(lease_token.encode("utf-8")).hexdigest(),
    }).scalar_one_or_none()
    if row is None:
        return False
    _insert_event(connection, event)
    return True


def get_runtime_run(connection: Connection, run_id: str) -> RuntimeRun | None:
    """현재 실행 시도와 런타임 상태를 Lease 인증정보 없이 조회"""
    row = connection.execute(text(f"""
        SELECT {RUN_COLUMNS} FROM runtime_runs WHERE run_id = :run_id
    """), {"run_id": run_id}).mappings().one_or_none()
    return RuntimeRun.model_validate(dict(row)) if row is not None else None


def read_expired_runtime_attempt(connection: Connection, role_id: str) -> ExpiredRuntimeAttempt | None:
    """역할별로 만료된 명령 한 건을 조회하고 예약 리서치 경로를 제외"""
    row = connection.execute(text("""
        SELECT run.*, task.lease_token, task.parent_task_id, choice.choice_json
        FROM runtime_runs AS run
        JOIN tasks AS task USING (task_id)
        JOIN task_commands AS command USING (task_id)
        LEFT JOIN task_runtime_choices AS choice USING (task_id)
        WHERE command.role_id = :role_id AND task.status = 'running'
            AND task.lease_token IS NOT NULL AND task.lease_expires_at <= unixepoch()
            AND run.status IN ('reserved', 'running')
            AND NOT EXISTS (SELECT 1 FROM research_schedule_runs WHERE task_id = task.task_id)
        ORDER BY task.lease_expires_at, task.task_id LIMIT 1
    """), {"role_id": role_id}).mappings().one_or_none()
    if row is None:
        return None
    run = RuntimeRun.model_validate({name: row[name] for name in RuntimeRun.model_fields})
    return ExpiredRuntimeAttempt(run, row.lease_token, row.parent_task_id, row.choice_json)


def expire_runtime_attempt(connection: Connection, expired: ExpiredRuntimeAttempt) -> bool:
    """현재 임대와 순번이 그대로 만료된 경우에만 종료 이벤트를 최초 한 번 추가"""
    run = expired.run
    row = connection.execute(text("""
        UPDATE runtime_runs
        SET status = 'timed_out', last_seq = last_seq + 1, error_code = 'timeout',
            quota_reset_at = NULL, updated_at = unixepoch()
        WHERE run_id = :run_id AND attempt_id = :attempt_id AND last_seq = :last_seq
            AND lease_binding = :lease_binding AND status IN ('reserved', 'running')
            AND EXISTS (
                SELECT 1 FROM tasks WHERE task_id = runtime_runs.task_id AND status = 'running'
                    AND lease_token = :lease_token AND lease_expires_at <= unixepoch()
            )
        RETURNING last_seq
    """), {
        "run_id": run.run_id, "attempt_id": run.attempt_id, "last_seq": run.last_seq,
        "lease_binding": sha256(expired.lease_token.encode("utf-8")).hexdigest(), "lease_token": expired.lease_token,
    }).scalar_one_or_none()
    if row is None:
        return False
    _insert_event(connection, RuntimeEvent(run_id=run.run_id, attempt_id=run.attempt_id, seq=row,
                                           kind="timed_out", error_code="timeout"))
    return True


def last_subscription_limit(connection: Connection, runtime: RuntimeKind) -> SubscriptionLimitObservation | None:
    """같은 공급자의 유효한 갱신 대기 정보를 최근 소진 이력보다 우선 조회"""
    row = connection.execute(text("""
        SELECT updated_at, quota_reset_at
        FROM runtime_runs
        WHERE runtime = :runtime AND error_code = 'subscription_limit'
        ORDER BY CASE WHEN quota_reset_at > unixepoch() THEN quota_reset_at END DESC,
                 updated_at DESC, quota_reset_at DESC, run_id
        LIMIT 1
    """), {"runtime": runtime}).one_or_none()
    return SubscriptionLimitObservation(row.updated_at, row.quota_reset_at) if row else None


def last_subscription_attempt(connection: Connection, runtime: SubscriptionKind) -> RowMapping | None:
    """운영 진단에 필요한 최신 시도의 상태와 정규화된 오류만 조회"""
    return connection.execute(text("""
        SELECT status, error_code, updated_at
        FROM runtime_runs WHERE runtime = :runtime
        ORDER BY updated_at DESC, rowid DESC LIMIT 1
    """), {"runtime": runtime}).mappings().one_or_none()


def list_runtime_events(
    connection: Connection, run_id: str, *, after_seq: int = 0, limit: int = 100,
) -> list[RuntimeEvent]:
    """공개 작업 SSE와 별개인 실행 순번으로 제한된 이벤트 재생"""
    if after_seq < 0 or not 1 <= limit <= 100:
        raise ValueError("이벤트 커서는 0 이상이고 한 페이지는 1~100건이어야 합니다.")
    rows = connection.execute(text("""
        SELECT run_id, seq, attempt_id, kind, error_code FROM runtime_events
        WHERE run_id = :run_id AND seq > :after_seq ORDER BY seq LIMIT :limit
    """), {"run_id": run_id, "after_seq": after_seq, "limit": limit}).mappings()
    return [RuntimeEvent.model_validate(dict(row)) for row in rows]
