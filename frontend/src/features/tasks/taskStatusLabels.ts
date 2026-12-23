/* 작업 상태 분류 집합, 한글 라벨 매핑 및 상대 시각 포맷 유틸리티 */

import type { TaskKind, TaskSummary } from './taskSummary'


export type TaskFilter = 'all' | 'active' | 'awaiting_decision' | 'completed' | 'failed'


export const RUNNING_TASK_STATUSES: ReadonlySet<string> = new Set(['running', 'planning'])

export const QUEUED_TASK_STATUSES: ReadonlySet<string> = new Set([
    'queued',
    'waiting_children',
    'waiting_dependencies',
    'waiting_retry',
])

export const ACTIVE_TASK_STATUSES: ReadonlySet<string> = new Set([
    ...RUNNING_TASK_STATUSES,
    ...QUEUED_TASK_STATUSES,
])

export const AWAITING_DECISION_STATUSES: ReadonlySet<string> = new Set([
    'waiting_approval',
    'waiting_change_approval',
    'waiting_change_decision',
])

export const ACTIVE_PULSE_STATUSES: ReadonlySet<string> = new Set([
    'running',
    ...AWAITING_DECISION_STATUSES,
])

export const statusLabels: Record<string, string> = {
    queued: '대기 중',
    running: '실행 중',
    waiting_approval: '승인 대기',
    waiting_change_approval: '변경안 승인 대기',
    waiting_change_decision: '후속 선택 대기',
    planning: '계획 대기',
    waiting_children: '하위 작업 대기',
    waiting_dependencies: '선행 작업 대기',
    waiting_retry: '재시도 대기',
    blocked: '차단됨',
    cancelled: '취소됨',
    completed: '완료',
    failed: '실패',
}

export const roleLabels: Record<string, string> = {
    pm: 'PM',
    planner: 'Planner',
    researcher: 'Researcher',
    developer: 'Developer',
    qa: 'QA',
    editor: 'Editor',
}

export const taskKindLabels: Record<TaskKind, string> = {
    review: 'PR 리뷰',
    command: '명령',
    research: '정기 리서치',
    task: '작업',
}

const dateTimeFormatter = new Intl.DateTimeFormat('ko-KR', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
})


/**
 * ISO 타임스탬프를 24시간 이내 상대 시각 또는 `MM. DD. HH:MM` 형식으로 변환
 *
 * @param iso UTC ISO 타임스탬프 문자열
 * @returns 포맷된 시각 문자열 또는 파싱 불가 시 null
 */
export function formatTaskTimestamp(iso: string | null | undefined): string | null {
    if (!iso) return null
    const parsed = Date.parse(iso)
    if (Number.isNaN(parsed)) return null

    const diffSeconds = Math.floor((Date.now() - parsed) / 1000)
    if (diffSeconds >= 0 && diffSeconds < 60) return '방금 전'
    if (diffSeconds >= 60 && diffSeconds < 3600) return `${Math.floor(diffSeconds / 60)}분 전`
    if (diffSeconds >= 3600 && diffSeconds < 86400) return `${Math.floor(diffSeconds / 3600)}시간 전`
    return dateTimeFormatter.format(new Date(parsed))
}


/** 작업 항목이 현재 선택된 목록 상태 필터에 해당하는지 판별 */
export function matchesTaskFilter(task: Pick<TaskSummary, 'status'>, filter: TaskFilter): boolean {
    if (filter === 'all') return true
    if (filter === 'active') return ACTIVE_TASK_STATUSES.has(task.status)
    if (filter === 'awaiting_decision') return AWAITING_DECISION_STATUSES.has(task.status)
    return task.status === filter
}
