import { apiFetch, createApiError, requestVoid } from '../../shared/api/apiClient'
import type { WebSearchMode } from '../tasks/webSearchMode'


export const RESEARCH_SCHEDULES_PATH = '/api/research-schedules'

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

type ResearchRunAttempt = {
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


const RESEARCH_AUTH_STATUS_MESSAGES = {
    401: 'GitHub 계정을 다시 연결해 주세요.',
} as const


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
