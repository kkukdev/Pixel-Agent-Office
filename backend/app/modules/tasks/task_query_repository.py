"""작업 단건·목록·SSE 스냅샷·상태 변경 이력 및 리뷰 집계 조회 저장소 모듈"""

from collections.abc import Sequence

from sqlalchemy import text
from sqlalchemy.engine import Connection, RowMapping

from app.core import database as app_database


def get_task(task_id: str) -> RowMapping | None:
    """작업 ID로 작업 본체·리뷰·명령·권한 요청·변경 요청·스냅샷 QA 통합 조회

    Args:
        task_id: 조회할 작업 ID

    Returns:
        통합 조회 행 매핑(미존재 시 None)
    """
    with app_database.engine.connect() as connection:
        # 권한 요청은 승인 대기 중인 최초 1건, 변경 요청은 미처리 항목을 우선 선택
        return connection.execute(
            text("""
                SELECT t.task_id, t.parent_task_id, t.target_repo_id, t.status, t.priority, t.permission_mode,
                       t.web_search_mode, t.search_trace_json, t.created_at, t.result_markdown, t.error_code,
                       review.pull_number AS review_pull_number,
                       schedule_run.schedule_id AS research_schedule_id,
                       publication.mode AS review_publish_mode,
                       publication.github_url AS github_review_url,
                       publication.error_code AS review_publication_error,
                       command.role_id AS command_role_id,
                       command.routing_mode AS command_routing_mode,
                       command.instruction AS command_instruction,
                       choice.choice_json AS runtime_choice,
                       run.profile_id AS runtime_profile_id,
                       run.runtime AS runtime_kind,
                       run.selection_mode AS runtime_mode,
                       run.status AS runtime_status,
                       run.error_code AS runtime_error_code,
                       run.quota_reset_at AS runtime_quota_reset_at,
                       plan_snapshot.project_id AS plan_workspace_project_id,
                       plan_snapshot.snapshot_sha AS plan_workspace_sha,
                       CASE WHEN qa.parent_task_id IS NOT NULL THEN json_object(
                           'status', qa.status, 'snapshot_sha', plan_snapshot.snapshot_sha,
                           'source_task_id', qa.source_task_id, 'review_task_id', qa.review_task_id,
                           'rework_count', qa.rework_count, 'result', json(qa_review.result_json)
                       ) END AS snapshot_qa_json,
                       pending.request_id AS permission_request_id,
                       pending.tool_action AS permission_tool_action,
                       pending.resource_repo_id AS permission_resource_repo_id,
                       pending.reason AS permission_reason,
                       change.request_id AS change_request_id,
                       change.original_requirement AS change_original_requirement,
                       change.proposed_change AS change_proposed_change,
                       change.reason AS change_reason,
                       change.impact AS change_impact,
                       change.alternatives AS change_alternatives,
                       change.status AS change_status,
                       change.follow_up AS change_follow_up
                FROM tasks AS t
                LEFT JOIN github_review_runs AS review ON review.task_id = t.task_id
                LEFT JOIN research_schedule_runs AS schedule_run ON schedule_run.task_id = t.task_id
                LEFT JOIN github_review_publications AS publication ON publication.task_id = t.task_id
                LEFT JOIN task_commands AS command ON command.task_id = t.task_id
                LEFT JOIN task_runtime_choices AS choice ON choice.task_id = t.task_id
                LEFT JOIN runtime_runs AS run ON run.task_id = t.task_id
                LEFT JOIN pm_snapshot_qa AS qa ON qa.parent_task_id = t.task_id
                LEFT JOIN pm_plan_snapshots AS plan_snapshot ON plan_snapshot.parent_task_id = t.task_id
                LEFT JOIN pm_snapshot_reviews AS qa_review ON qa_review.review_task_id = qa.review_task_id
                LEFT JOIN permission_requests AS pending
                    ON t.status = 'waiting_approval'
                    AND pending.request_id = (
                        SELECT r.request_id FROM permission_requests AS r
                        WHERE r.task_id = t.task_id
                            AND r.resource_repo_id = t.target_repo_id
                            AND r.status = 'pending'
                        ORDER BY r.created_at, r.request_id
                        LIMIT 1
                    )
                LEFT JOIN change_requests AS change
                    ON change.request_id = (
                        SELECT r.request_id FROM change_requests AS r
                        WHERE r.task_id = t.task_id
                        ORDER BY (r.status = 'pending' OR (r.status = 'denied' AND r.follow_up IS NULL)) DESC,
                                 r.created_at DESC, r.rowid DESC
                        LIMIT 1
                    )
                WHERE t.task_id = :task_id
            """),
            {
                "task_id": task_id,
            },
        ).mappings().one_or_none()


def _list_tasks(connection: Connection, limit: int, offset: int) -> Sequence[RowMapping]:
    """주어진 연결에서 최신 등록순 작업 요약 행 조회"""
    return connection.execute(
        text("""
            SELECT t.task_id,
                   t.target_repo_id,
                   t.status,
                   t.permission_mode,
                   t.created_at,
                   command.role_id AS command_role_id,
                   command.instruction AS command_instruction,
                   review.pull_number AS review_pull_number,
                   schedule_run.schedule_id AS research_schedule_id
            FROM tasks AS t
            LEFT JOIN task_commands AS command ON command.task_id = t.task_id
            LEFT JOIN github_review_runs AS review ON review.task_id = t.task_id
            LEFT JOIN research_schedule_runs AS schedule_run ON schedule_run.task_id = t.task_id
            ORDER BY t.created_at DESC, t.task_id DESC
            LIMIT :limit OFFSET :offset
        """),
        {
            "limit": limit,
            "offset": offset,
        },
    ).mappings().all()


def list_tasks(limit: int, offset: int) -> Sequence[RowMapping]:
    """최신 등록순으로 지정된 offset·limit 범위의 작업 목록 조회"""
    with app_database.engine.connect() as connection:
        return _list_tasks(connection, limit, offset)


def read_task_snapshot() -> tuple[int, int, Sequence[RowMapping]]:
    """보관 중인 상태 이벤트 ID 범위와 최근 작업 20건을 동일 읽기 스냅샷에서 조회"""
    with app_database.engine.connect() as connection:
        oldest_id, newest_id = connection.execute(
            text("""
                SELECT
                    COALESCE((SELECT id FROM task_status_history ORDER BY id LIMIT 1), 0),
                    COALESCE((SELECT id FROM task_status_history ORDER BY id DESC LIMIT 1), 0)
            """)
        ).one()
        return oldest_id, newest_id, _list_tasks(connection, limit=20, offset=0)


def list_task_status_events(after_id: int) -> Sequence[RowMapping]:
    """마지막 전송 이벤트 ID 이후의 상태 변경 이력을 오래된 순으로 최대 100건 조회"""
    with app_database.engine.connect() as connection:
        return connection.execute(
            text("""
                SELECT id, task_id, previous_status, status
                FROM task_status_history
                WHERE id > :after_id
                ORDER BY id
                LIMIT 100
            """),
            {"after_id": after_id},
        ).mappings().all()


def count_active_reviews() -> tuple[int, int]:
    """대기 중(`queued`) 및 실행 중(`running`) GitHub PR 리뷰 건수 반환"""
    with app_database.engine.connect() as connection:
        queued, running = connection.execute(
            text("""
                SELECT
                    COUNT(CASE WHEN t.status = 'queued' THEN 1 END),
                    COUNT(CASE WHEN t.status = 'running' THEN 1 END)
                FROM tasks AS t
                JOIN github_review_runs AS r ON r.task_id = t.task_id
                WHERE t.status IN ('queued', 'running')
            """)
        ).one()
        return queued, running
