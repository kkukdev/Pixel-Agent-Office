/**
 * 작업 상세·웹 검색 조사 과정·PR 리뷰 게시 응답 타입 및 런타임 형식 검증 유틸리티
 */

import { isTaskRuntimeStatus, type TaskRuntimeStatus } from '../settings/runtime/runtimeApi'
import { isSnapshotQaStatus, type SnapshotQaStatus } from './snapshotQa'
import type { TaskKind } from './taskSummary'
import type { WebSearchMode } from './webSearchMode'


export type ReviewPublicationMode = 'internal' | 'github' | 'both'

export type ReviewPublicationInfo = {
    mode: ReviewPublicationMode
    github_url: string | null
    error_code: string | null
}

export type PendingPermissionRequest = {
    request_id: string
    tool_action: string
    resource_repo_id: string
    reason: string
}

export type ChangeFollowUp = 'explore_alternatives' | 'pm_replan' | 'stop'

export type RequirementChangeRequest = {
    request_id: string
    original_requirement: string
    proposed_change: string
    reason: string
    impact: string
    alternatives: string | null
    status: 'pending' | 'approved' | 'denied'
    follow_up: ChangeFollowUp | null
}

export type SearchTraceStatus = 'disabled' | 'skipped_no_key' | 'not_needed' | 'searched' | 'failed'

export type SearchStopReason =
    | 'disabled'
    | 'skipped_no_key'
    | 'not_needed'
    | 'sufficient'
    | 'max_rounds'
    | 'query_budget'
    | 'time_budget'
    | 'no_new_queries'
    | 'search_failed'

export type TaskSearchRoundTrace = {
    round_number: number
    query_count: number
    result_count: number
    extracted_count: number
    sufficient: boolean | null
}

export type TaskSearchTrace = {
    effective_mode: WebSearchMode
    status: SearchTraceStatus
    rounds_completed: number
    max_rounds: number
    total_queries: number
    extracted_count: number
    source_count: number
    stop_reason: SearchStopReason
    rounds: TaskSearchRoundTrace[]
}

export type TaskDetail = {
    task_id: string
    parent_task_id: string | null
    status: string
    priority: number
    permission_mode: string
    web_search_mode?: WebSearchMode | null
    search_trace?: TaskSearchTrace | null
    runtime?: TaskRuntimeStatus | null
    workspace_project_id?: string | null
    snapshot_qa?: SnapshotQaStatus | null
    task_kind?: TaskKind | null
    role_id?: string | null
    summary?: string | null
    pull_number?: number | null
    created_at?: string | null
    command: {
        role_id: string
        routing_mode: 'direct' | 'orchestrated'
        instruction: string
    } | null
    pending_permission_request: PendingPermissionRequest | null
    change_request: RequirementChangeRequest | null
    review_publication: ReviewPublicationInfo | null
    result_markdown: string | null
    error_code: string | null
}

export type TaskFeedback = {
    status: 'saved' | 'error'
    message: string
}

const VALID_TASK_KINDS = new Set<string>(['review', 'command', 'research', 'task'])
const VALID_PUBLICATION_MODES = new Set<string>(['internal', 'github', 'both'])
const VALID_PERMISSION_MODES = new Set<string>(['A', 'B', 'C'])
const VALID_WEB_SEARCH_MODES = new Set<string>(['auto', 'on', 'off'])
const VALID_ROUTING_MODES = new Set<string>(['direct', 'orchestrated'])
const VALID_CHANGE_STATUSES = new Set<string>(['pending', 'approved', 'denied'])
const VALID_CHANGE_FOLLOW_UPS = new Set<string>(['explore_alternatives', 'pm_replan', 'stop'])
const VALID_SEARCH_TRACE_STATUSES = new Set<string>([
    'disabled',
    'skipped_no_key',
    'not_needed',
    'searched',
    'failed',
])
const VALID_SEARCH_STOP_REASONS = new Set<string>([
    'disabled',
    'skipped_no_key',
    'not_needed',
    'sufficient',
    'max_rounds',
    'query_budget',
    'time_budget',
    'no_new_queries',
    'search_failed',
])

const SEARCH_STOP_REASON_LABELS: Record<SearchStopReason, string> = {
    disabled: '검색 비활성',
    skipped_no_key: '검색 API 키 미등록',
    not_needed: '검색 불필요 판단',
    sufficient: '충분한 근거 확보',
    max_rounds: '최대 회전 도달',
    query_budget: '총 쿼리 상한 도달',
    time_budget: '시간 예산 도달',
    no_new_queries: '추가 신규 쿼리 없음',
    search_failed: '검색 오류 폴백',
}


/**
 * 다회전 웹 검색 조사 과정 요약 객체의 필드·회전 배열 형식 검증
 *
 * @param value 서버에서 수신한 조사 과정 요약 객체
 * @returns 유효한 `TaskSearchTrace` 여부
 */
export function isValidTaskSearchTrace(value: unknown): value is TaskSearchTrace {
    if (typeof value !== 'object' || value === null) return false
    const trace = value as Partial<TaskSearchTrace>
    if (
        typeof trace.effective_mode !== 'string'
        || !VALID_WEB_SEARCH_MODES.has(trace.effective_mode)
        || typeof trace.status !== 'string'
        || !VALID_SEARCH_TRACE_STATUSES.has(trace.status)
        || !Number.isSafeInteger(trace.rounds_completed)
        || (trace.rounds_completed as number) < 0
        || !Number.isSafeInteger(trace.max_rounds)
        || (trace.max_rounds as number) < 1
        || !Number.isSafeInteger(trace.total_queries)
        || (trace.total_queries as number) < 0
        || !Number.isSafeInteger(trace.extracted_count)
        || (trace.extracted_count as number) < 0
        || !Number.isSafeInteger(trace.source_count)
        || (trace.source_count as number) < 0
        || typeof trace.stop_reason !== 'string'
        || !VALID_SEARCH_STOP_REASONS.has(trace.stop_reason)
        || !Array.isArray(trace.rounds)
    ) {
        return false
    }

    return trace.rounds.every((round) => {
        if (typeof round !== 'object' || round === null) return false
        const entry = round as Partial<TaskSearchRoundTrace>
        return (
            Number.isSafeInteger(entry.round_number)
            && (entry.round_number as number) >= 1
            && Number.isSafeInteger(entry.query_count)
            && (entry.query_count as number) >= 0
            && Number.isSafeInteger(entry.result_count)
            && (entry.result_count as number) >= 0
            && Number.isSafeInteger(entry.extracted_count)
            && (entry.extracted_count as number) >= 0
            && (entry.sufficient === null || entry.sufficient === undefined || typeof entry.sufficient === 'boolean')
        )
    })
}


/**
 * 작업 상세 배지용 웹 검색 조사 과정 한 줄 요약 생성
 *
 * @param trace 작업에 저장된 조사 과정 요약
 * @returns 표시할 요약 문구 또는 비활성 시 null
 */
export function formatSearchTraceSummary(trace: TaskSearchTrace): string | null {
    if (trace.status === 'searched') {
        const parts: string[] = [`${trace.rounds_completed}회전 검색`]
        if (trace.extracted_count > 0) {
            parts.push(`본문 ${trace.extracted_count}건 분석`)
        }
        if (trace.source_count > 0) {
            parts.push(`출처 ${trace.source_count}건`)
        }
        return parts.join(' · ')
    }
    if (trace.status === 'not_needed') return '검색 생략 (모델 판단)'
    if (trace.status === 'skipped_no_key') return '검색 생략 (키 미등록)'
    if (trace.status === 'failed') return '웹 검색 실패 (기본 응답)'
    return null
}


/**
 * 조사 루프 종료 사유 코드를 한국어 레이블로 변환
 *
 * @param reason 조사 루프 종료 사유 코드
 * @returns 사용자 표시용 한국어 레이블
 */
export function formatSearchStopReasonLabel(reason: SearchStopReason): string {
    return SEARCH_STOP_REASON_LABELS[reason] ?? reason
}


/**
 * PR 리뷰 게시 결과 객체의 모드·GitHub URL·오류 코드 형식 검증
 *
 * @param value 서버에서 수신한 게시 결과 객체
 * @returns 유효한 `ReviewPublicationInfo` 여부
 */
export function isValidReviewPublication(value: unknown): value is ReviewPublicationInfo {
    if (typeof value !== 'object' || value === null) return false
    const publication = value as Partial<ReviewPublicationInfo>
    return (
        typeof publication.mode === 'string'
        && VALID_PUBLICATION_MODES.has(publication.mode)
        && (publication.github_url === null || (
            typeof publication.github_url === 'string'
            && publication.github_url.startsWith('https://github.com/')
        ))
        && (publication.error_code === null || typeof publication.error_code === 'string')
    )
}


/**
 * 작업 상세 조회 응답 전체의 스키마 정합성 검증
 *
 * @param value 서버에서 수신한 작업 상세 응답 객체
 * @param expectedTaskId 요청한 작업 ID
 * @returns 유효한 `TaskDetail` 여부
 */
export function isValidTaskDetail(value: unknown, expectedTaskId: string): value is TaskDetail {
    if (typeof value !== 'object' || value === null) return false
    const task = value as TaskDetail
    const pending = task.pending_permission_request
    const change = task.change_request
    const command = task.command
    const publication = task.review_publication

    if (
        task.task_id !== expectedTaskId
        || (task.parent_task_id != null && typeof task.parent_task_id !== 'string')
        || typeof task.status !== 'string'
        || !Number.isSafeInteger(task.priority)
        || !VALID_PERMISSION_MODES.has(task.permission_mode)
        || (task.web_search_mode != null && !VALID_WEB_SEARCH_MODES.has(task.web_search_mode))
        || (task.runtime != null && !isTaskRuntimeStatus(task.runtime))
        || (task.workspace_project_id != null && (typeof task.workspace_project_id !== 'string'
            || !/^[a-z0-9][a-z0-9-]{0,63}$/.test(task.workspace_project_id)))
        || (task.snapshot_qa != null && !isSnapshotQaStatus(task.snapshot_qa))
        || (task.task_kind != null && !VALID_TASK_KINDS.has(task.task_kind))
        || (task.role_id != null && typeof task.role_id !== 'string')
        || (task.summary != null && typeof task.summary !== 'string')
        || (task.pull_number != null && !Number.isSafeInteger(task.pull_number))
        || (task.created_at != null && typeof task.created_at !== 'string')
        || (task.result_markdown !== null && typeof task.result_markdown !== 'string')
        || (task.error_code !== null && typeof task.error_code !== 'string')
    ) {
        return false
    }

    if (command != null && (
        typeof command.role_id !== 'string'
        || typeof command.instruction !== 'string'
        || !VALID_ROUTING_MODES.has(command.routing_mode)
    )) {
        return false
    }

    if (pending != null && (
        typeof pending.request_id !== 'string'
        || typeof pending.tool_action !== 'string'
        || typeof pending.resource_repo_id !== 'string'
        || typeof pending.reason !== 'string'
    )) {
        return false
    }

    if (change != null && (
        typeof change.request_id !== 'string'
        || typeof change.original_requirement !== 'string'
        || typeof change.proposed_change !== 'string'
        || typeof change.reason !== 'string'
        || typeof change.impact !== 'string'
        || (change.alternatives !== null && typeof change.alternatives !== 'string')
        || !VALID_CHANGE_STATUSES.has(change.status)
        || (change.follow_up !== null && !VALID_CHANGE_FOLLOW_UPS.has(change.follow_up))
    )) {
        return false
    }

    if (publication != null && !isValidReviewPublication(publication)) {
        return false
    }

    if (task.search_trace != null && !isValidTaskSearchTrace(task.search_trace)) {
        return false
    }

    return true
}


/**
 * 작업 상세 헤더에 표시할 대표 제목 결정
 *
 * @param task 작업 상세 객체
 * @returns 요약·PR 번호·명령 첫 줄·작업 ID 순으로 도출한 제목 문자열
 */
export function resolveTaskHeading(task: TaskDetail): string {
    const summary = task.summary?.trim()
    if (summary) return summary
    if (task.pull_number != null) return `PR #${task.pull_number} 리뷰`
    if (task.command?.instruction) {
        const firstLine = task.command.instruction.split(/\r?\n/).find((line) => line.trim())?.trim()
        if (firstLine) {
            return firstLine.length > 90 ? `${firstLine.slice(0, 89)}…` : firstLine
        }
    }
    return `작업 #${task.task_id.slice(0, 8)}`
}


/**
 * 작업 상세에서 PR 리뷰 게시 카드 표시 및 수동 게시 가능 여부 판별
 * 레거시 PR 리뷰 결과(`task_kind` 누락 시 `pull_number` 또는 `review_publication` 존재) 호환 유지
 *
 * @param task 작업 상세 객체
 * @returns 게시 카드 표시 여부 및 수동 게시 가능 여부
 */
export function resolveReviewPublicationVisibility(task: TaskDetail | null): {
    isCompletedReview: boolean
    canManualPublish: boolean
    showPublicationCard: boolean
} {
    const isCompletedReview = Boolean(
        task
        && task.status === 'completed'
        && task.result_markdown
        && (task.task_kind === 'review' || task.pull_number != null || task.review_publication !== null),
    )
    const canManualPublish = Boolean(isCompletedReview && !task?.review_publication?.github_url)
    const showPublicationCard = Boolean(task?.review_publication || isCompletedReview)
    return { isCompletedReview, canManualPublish, showPublicationCard }
}
