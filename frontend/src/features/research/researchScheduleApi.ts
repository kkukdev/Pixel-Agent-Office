/** 정기 리서치 예약 조회·등록·상태 변경·삭제 및 회차 목록 API 계약 모듈 */

import { apiFetch, createApiError, requestVoid } from '../../shared/api/apiClient'
import type { WebSearchMode } from '../tasks/webSearchMode'


export const RESEARCH_SCHEDULES_PATH = '/api/research-schedules'
export const RESEARCH_SCHEDULES_PAGE_SIZE = 20

export type ResearchTimeMode = 'start_at' | 'deliver_by'
export type PermissionMode = 'A' | 'B' | 'C'
export type DeliveryStatus = 'pending' | 'on_time' | 'late' | 'overdue' | 'undelivered'

export type ResearchSchedule = {
    schedule_id: string
    instruction: string
    time_mode: ResearchTimeMode
    local_time: string
    utc_offset_minutes: number
    lead_minutes: number | null
    recovery_window_minutes: number
    max_retries: number
    permission_mode: PermissionMode
    web_search_mode?: WebSearchMode | null
    enabled: boolean
}

export type ResearchRunAttempt = {
    attempt_number: number
    finished_at: string
    error_code: string | null
    retry_at: string | null
}

export type ResearchRun = {
    local_date: string
    task_id: string
    status: string
    scheduled_start_at: string
    delivery_due_at: string | null
    enqueued_at: string
    completed_at: string | null
    delivery_status: DeliveryStatus | null
    max_retries: number
    next_retry_at: string | null
    attempts: ResearchRunAttempt[]
}

export type CreateResearchSchedulePayload = {
    instruction: string
    time_mode: ResearchTimeMode
    local_time: string
    utc_offset_minutes: number
    lead_minutes?: number
    recovery_window_minutes: number
    max_retries: number
    permission_mode: PermissionMode
    web_search_mode: WebSearchMode
    confirm_autonomous: boolean
}


const RESEARCH_AUTH_STATUS_MESSAGES = {
    401: 'GitHub 계정을 다시 연결해 주세요.',
} as const


/** 지정 페이지의 정기 리서치 예약 목록 조회 API 경로 구성 (다음 페이지 유무 판별용 +1 조회) */
export function buildResearchSchedulesPagePath(
    page: number,
    pageSize = RESEARCH_SCHEDULES_PAGE_SIZE,
): string {
    return `${RESEARCH_SCHEDULES_PATH}?limit=${pageSize + 1}&offset=${page * pageSize}`
}

/** 개별 정기 리서치 예약 변경·삭제 API 경로 구성 */
export function buildResearchSchedulePath(scheduleId: string): string {
    return `${RESEARCH_SCHEDULES_PATH}/${encodeURIComponent(scheduleId)}`
}

/** 지정 정기 리서치 예약의 실행 회차 목록 조회 API 경로 구성 */
export function buildResearchScheduleRunsPath(scheduleId: string): string {
    return `${buildResearchSchedulePath(scheduleId)}/runs`
}


/**
 * 정기 리서치 예약 신규 등록(`POST`) 또는 상태 변경(`PATCH`) 요청 수행
 *
 * @param path 요청 대상 예약 API 경로
 * @param method HTTP 메서드(`POST` 또는 `PATCH`)
 * @param body 저장할 예약 요청 본문
 * @param signal 요청 취소용 AbortSignal
 * @returns 서버가 반환한 저장된 `ResearchSchedule` 객체
 */
export async function saveResearchSchedule(
    path: string,
    method: 'POST' | 'PATCH',
    body: Record<string, unknown>,
    signal: AbortSignal,
): Promise<ResearchSchedule> {
    const response = await apiFetch(path, {
        method,
        action: method === 'POST' ? 'research-schedule-create' : 'research-schedule-update',
        jsonBody: body,
        signal,
    })
    if (!response.ok) {
        throw await createApiError(
            response,
            '리서치 예약을 저장하지 못했습니다.',
            RESEARCH_AUTH_STATUS_MESSAGES,
        )
    }
    const payload = await response.json().catch(() => null)
    if (typeof payload?.schedule_id !== 'string' || typeof payload.enabled !== 'boolean') {
        throw new Error('저장된 예약 정보를 확인할 수 없습니다.')
    }
    return payload
}

/** 신규 정기 리서치 예약 등록 요청 */
export function createResearchSchedule(
    payload: CreateResearchSchedulePayload,
    signal: AbortSignal,
): Promise<ResearchSchedule> {
    return saveResearchSchedule(RESEARCH_SCHEDULES_PATH, 'POST', payload, signal)
}

/** 지정 정기 리서치 예약의 활성·일시 중지 상태 전환 요청 */
export function toggleResearchScheduleEnabled(
    scheduleId: string,
    enabled: boolean,
    signal: AbortSignal,
): Promise<ResearchSchedule> {
    return saveResearchSchedule(buildResearchSchedulePath(scheduleId), 'PATCH', { enabled }, signal)
}


/**
 * 지정된 정기 리서치 예약 삭제 요청(`DELETE`) 수행
 *
 * @param path 삭제 대상 예약 API 경로
 * @param signal 요청 취소용 AbortSignal
 */
export async function deleteResearchSchedule(path: string, signal: AbortSignal): Promise<void> {
    await requestVoid(path, {
        method: 'DELETE',
        action: 'research-schedule-delete',
        expectedStatus: 204,
        signal,
        fallbackMessage: '리서치 예약을 삭제하지 못했습니다.',
        statusMessages: RESEARCH_AUTH_STATUS_MESSAGES,
    })
}

/** 예약 ID 기준 정기 리서치 예약 삭제 요청 */
export function removeResearchSchedule(scheduleId: string, signal: AbortSignal): Promise<void> {
    return deleteResearchSchedule(buildResearchSchedulePath(scheduleId), signal)
}
