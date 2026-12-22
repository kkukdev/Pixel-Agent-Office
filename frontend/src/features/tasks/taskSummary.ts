/** 작업 목록 및 요약 카운트 API에서 공유하는 작업 요약 타입 정의 */

export type TaskKind = 'review' | 'command' | 'research' | 'task'

export interface TaskSummary {
    task_id: string
    target_repo_id: number | null
    status: string
    task_kind?: TaskKind
    role_id?: string | null
    summary?: string | null
    pull_number?: number | null
    permission_mode?: 'A' | 'B' | 'C' | null
    created_at?: string | null
}
