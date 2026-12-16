/**
 * 작업 상세·PR 리뷰 게시 응답 타입 및 런타임 형식 검증 유틸리티
 */

import type { TaskKind } from '../tasks/taskSummary'
import type { WebSearchMode } from '../tasks/webSearchMode'
import type { RequirementChangeRequest } from './ReviewChangePanel'
import type { PendingPermissionRequest } from './ReviewPermissionPanel'


export type ReviewPublicationMode = 'internal' | 'github' | 'both'

export type ReviewPublicationInfo = {
    mode: ReviewPublicationMode
    github_url: string | null
    error_code: string | null
}

export type ReviewTask = {
    task_id: string
    parent_task_id: string | null
    status: string
    priority: number
    permission_mode: string
    web_search_mode?: WebSearchMode | null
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
 * @returns 유효한 `ReviewTask` 여부
 */
export function isValidReviewTask(value: unknown, expectedTaskId: string): value is ReviewTask {
    if (typeof value !== 'object' || value === null) return false
    const task = value as ReviewTask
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

    return true
}


/**
 * 작업 상세 헤더에 표시할 대표 제목 결정
 *
 * @param task 작업 상세 객체
 * @returns 요약·PR 번호·명령 첫 줄·작업 ID 순으로 도출한 제목 문자열
 */
export function resolveTaskHeading(task: ReviewTask): string {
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
