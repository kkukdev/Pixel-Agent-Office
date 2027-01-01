"""단일 Preview 슬롯과 동일 봉인본의 시작·중지·재빌드 상태 전이"""

from time import time
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import Field
from sqlalchemy import text
from sqlalchemy.engine import Connection, RowMapping

from app.modules.previews.approval import PreviewBuildApproval
from app.modules.previews.console_events import BUILD_DIAGNOSTICS, HEALTH_DIAGNOSTICS, Diagnostic, Status, append_event
from app.modules.runtimes.contracts import ExecutionId, RuntimeContract
from app.modules.workspaces.workspace_store import ContentSha, WorkspaceOwner


TTL_SECONDS = 900
ACTIVE = ("building", "checking", "ready", "stopping")
ImageId = Annotated[str, Field(pattern=r"^sha256:[a-f0-9]{64}$")]


class PreviewConflict(ValueError):
    """슬롯이 점유 중이거나 실행 식별자·스냅샷·상태가 일치하지 않는 경우"""


class PreviewRun(RuntimeContract):
    """클라이언트에 제공하는 빌드와 HTTP 준비 상태의 공개 메타데이터"""

    run_id: ExecutionId
    task_id: ExecutionId
    project_id: str
    base_sha: str
    content_sha256: ContentSha
    builder_image_id: ImageId
    previous_run_id: ExecutionId | None
    status: Status
    created_at: int
    expires_at: int
    started_at: int | None
    built_at: int | None
    ready_at: int | None
    output_sha256: ContentSha | None


class PreviewJob(RuntimeContract):
    """신뢰된 호스트가 동일 실행을 재개하는 데 사용할 승인 정보"""

    run: PreviewRun
    approval: PreviewBuildApproval


class PreviewReport(RuntimeContract):
    """호스트의 빌드 완료·HTTP 확인·실패·정리 보고"""

    run_id: ExecutionId
    content_sha256: ContentSha
    builder_image_id: ImageId
    outcome: Literal["built", "healthy", "build_failed", "health_failed", "removed"]
    output_sha256: ContentSha | None = None
    diagnostic: Diagnostic | None = None


def _sweep(connection: Connection, now: int) -> None:
    """상태 결정 앞에 SQLite 쓰기 잠금을 얻고 TTL·승인 만료를 처리"""
    expired = connection.execute(text("""
        UPDATE preview_runs SET
            terminal_status = CASE WHEN status = 'queued' THEN NULL ELSE 'expired' END,
            status = CASE WHEN status = 'queued' THEN 'expired' ELSE 'stopping' END
        WHERE (status IN ('queued','building','checking','ready') AND expires_at <= :now)
           OR (status = 'queued' AND json_extract(approval_json, '$.expires_at') <= :now)
        RETURNING run_id, status
    """), {"now": now}).all()
    for run_id, status in expired:
        append_event(connection, run_id, status, now)


def _get(connection: Connection, run_id: str) -> RowMapping:
    """실행 ID의 행 조회 또는 미존재 알림"""
    row = connection.execute(text("SELECT * FROM preview_runs WHERE run_id = :id"), {"id": run_id}).mappings().one_or_none()
    if row is None:
        raise LookupError
    return row


def read_ready_job(connection: Connection, run_id: str) -> PreviewJob:
    """정지 요청·만료·오류 상태에 대한 산출물 접근 거절"""
    job = _job(_get(connection, run_id))
    if job.run.status != "ready" or job.run.expires_at <= time() or job.run.output_sha256 is None:
        raise LookupError
    return job


def _job(row: RowMapping) -> PreviewJob:
    """승인 정보에서 동일 스냅샷과 이미지 참조를 공개 상태에 연결"""
    approval = PreviewBuildApproval.model_validate_json(row.approval_json)
    fields = {key: row[key] for key in PreviewRun.model_fields if key in row}
    return PreviewJob(approval=approval, run=PreviewRun(**fields, base_sha=approval.base_sha,
                                                       content_sha256=approval.content_sha256, builder_image_id=approval.builder_image_id))


def _owned(connection: Connection, run_id: str, owner: WorkspaceOwner) -> PreviewJob:
    """현재 작업·설치 소유권과 일치하는 실행만 반환"""
    job = _job(_get(connection, run_id))
    if any(getattr(job.approval, field) != value for field, value in owner.model_dump().items()):
        raise LookupError
    return job


def read_console_run(connection: Connection, run_id: str, owner: WorkspaceOwner, snapshot_sha: str) -> PreviewRun:
    """작업·스냅샷과 동일한 실행의 콘솔 조회 범위 반환"""
    job = _owned(connection, run_id, owner)
    if job.run.content_sha256 != snapshot_sha:
        raise LookupError
    return job.run


def read_job_for_repository(
    connection: Connection, *, task_id: str, project_id: str, repo_id: int, installation_id: int, run_id: str | None = None,
) -> PreviewJob:
    """저장소 접근 범위를 재검증하고 핀이 바뀐 과거 실행도 조회·정리 허용"""
    _sweep(connection, int(time()))
    if run_id is None:
        run_id = connection.execute(text("""
            SELECT run_id FROM preview_runs WHERE project_id = :project AND task_id = :task ORDER BY rowid DESC LIMIT 1
        """), {"project": project_id, "task": task_id}).scalar_one_or_none()
        if run_id is None:
            raise LookupError
    job = _job(_get(connection, run_id))
    if (job.approval.task_id, job.approval.project_id, job.approval.repo_id, job.approval.installation_id) != (
        task_id, project_id, repo_id, installation_id,
    ):
        raise LookupError
    return job


def start_run(connection: Connection, approval: PreviewBuildApproval, previous_run_id: str | None = None) -> PreviewRun:
    """동일 승인 중복 시작은 기존 실행 반환, 재빌드는 이전 실행의 정리 뒤 예약"""
    now = int(time())
    _sweep(connection, now)
    owner = WorkspaceOwner.model_validate(approval.model_dump(include=set(WorkspaceOwner.model_fields)))
    current = connection.execute(text("""
        SELECT * FROM preview_runs WHERE status IN ('queued','building','checking','ready','stopping') ORDER BY rowid DESC
    """)).mappings().all()
    if previous_run_id:
        previous = _owned(connection, previous_run_id, owner)
        if (previous.run.content_sha256, previous.run.builder_image_id) != (approval.content_sha256, approval.builder_image_id):
            raise PreviewConflict
        successor = connection.execute(text("SELECT * FROM preview_runs WHERE previous_run_id = :id"),
                                       {"id": previous_run_id}).mappings().one_or_none()
        if successor is not None:
            return _job(successor).run
        if any(row.run_id != previous_run_id for row in current):
            raise PreviewConflict
        stop_run(connection, owner, previous_run_id)
    elif current:
        present = _job(current[0])
        if (present.run.status != "stopping"
            and (present.run.content_sha256, present.run.builder_image_id) == (approval.content_sha256, approval.builder_image_id)
            and all(getattr(present.approval, key) == value for key, value in owner.model_dump().items())):
            return present.run
        raise PreviewConflict
    run_id = str(uuid4())
    connection.execute(text("""
        INSERT INTO preview_runs (run_id, task_id, project_id, approval_json, previous_run_id, status, created_at, expires_at)
        VALUES (:id, :task, :project, :approval, :previous, 'queued', :now, :expires)
    """), {"id": run_id, "task": approval.task_id, "project": approval.project_id, "approval": approval.model_dump_json(),
           "previous": previous_run_id, "now": now, "expires": now + TTL_SECONDS})
    append_event(connection, run_id, "queued", now)
    return _job(_get(connection, run_id)).run


def stop_run(connection: Connection, owner: WorkspaceOwner, run_id: str) -> PreviewRun:
    """예약은 즉시 취소하고 실제 컨테이너가 있을 수 있는 실행은 정리 대기로 전환"""
    now = int(time())
    _sweep(connection, now)
    _owned(connection, run_id, owner)
    status = connection.execute(text("""
        UPDATE preview_runs SET status = CASE WHEN status = 'queued' THEN 'stopped' ELSE 'stopping' END,
            terminal_status = CASE WHEN status = 'queued' THEN NULL ELSE 'stopped' END
        WHERE run_id = :id AND status IN ('queued','building','checking','ready')
        RETURNING status
    """), {"id": run_id}).scalar_one_or_none()
    if status is not None:
        append_event(connection, run_id, status, now)
    return _job(_get(connection, run_id)).run


def claim_job(connection: Connection) -> PreviewJob | None:
    """재시작해도 활성 실행을 먼저 반환하고 빈 슬롯에만 새 실행 예약"""
    now = int(time())
    _sweep(connection, now)
    row = connection.execute(text("""
        SELECT * FROM preview_runs WHERE status IN ('queued','building','checking','ready','stopping')
        ORDER BY status = 'queued', rowid LIMIT 1
    """)).mappings().one_or_none()
    if row is None:
        return None
    if row.status == "queued":
        connection.execute(text("UPDATE preview_runs SET status = 'building', started_at = :now WHERE run_id = :id"),
                           {"id": row.run_id, "now": now})
        append_event(connection, row.run_id, "building", now)
        row = _get(connection, row.run_id)
    return _job(row)


def report_run(connection: Connection, report: PreviewReport) -> PreviewRun:
    """동일 실행·이미지·스냅샷을 대조해 허용된 단계와 해제 확인만 반영"""
    now = int(time())
    _sweep(connection, now)
    row = _get(connection, report.run_id)
    run = _job(row).run
    if (run.content_sha256, run.builder_image_id) != (report.content_sha256, report.builder_image_id):
        raise PreviewConflict
    outcome = report.outcome
    if report.diagnostic is not None and not (
        (outcome == "build_failed" and report.diagnostic in BUILD_DIAGNOSTICS)
        or (outcome == "health_failed" and report.diagnostic in HEALTH_DIAGNOSTICS)
    ):
        raise PreviewConflict
    status, terminal, built, ready, digest = run.status, row.terminal_status, run.built_at, run.ready_at, run.output_sha256
    if outcome == "built" and status == "building" and report.output_sha256 is not None:
        status, built, digest = "checking", now, report.output_sha256
    elif outcome == "healthy" and status == "checking" and digest == report.output_sha256:
        status, ready = "ready", now
    elif (outcome, status) in (("build_failed", "building"), ("health_failed", "checking"), ("health_failed", "ready")):
        status, terminal = "stopping", outcome
    elif outcome == "removed" and status == "stopping":
        status, terminal = terminal, None
    elif (outcome in ("built", "healthy") and status in ("checking", "ready") and digest == report.output_sha256
          and (outcome == "built" or status == "ready")) or (outcome == "removed" and status not in (*ACTIVE, "queued")):
        return run
    else:
        raise PreviewConflict
    connection.execute(text("""
        UPDATE preview_runs SET status = :status, terminal_status = :terminal, built_at = :built,
            ready_at = :ready, output_sha256 = :digest WHERE run_id = :id
    """), {"status": status, "terminal": terminal, "built": built, "ready": ready, "digest": digest, "id": run.run_id})
    append_event(connection, run.run_id, status, now, report.diagnostic)
    return _job(_get(connection, run.run_id)).run
