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


async function requireOk(response: Response, message: string) {
    if (response.status === 401) throw new Error('GitHub 계정을 다시 연결해 주세요.')
    if (response.ok) return

    const payload = await response.json().catch(() => null)
    throw new Error(typeof payload?.detail === 'string' ? payload.detail : message)
}


export async function saveResearchSchedule(
    path: string,
    method: 'POST' | 'PATCH',
    body: Record<string, unknown>,
    signal: AbortSignal,
): Promise<ResearchSchedule> {
    const response = await fetch(path, {
        method,
        headers: {
            'Content-Type': 'application/json',
            'X-Office-Action': method === 'POST' ? 'research-schedule-create' : 'research-schedule-update',
        },
        body: JSON.stringify(body),
        signal,
    })
    await requireOk(response, '리서치 예약을 저장하지 못했습니다.')
    const payload = await response.json().catch(() => null)
    if (typeof payload?.schedule_id !== 'string' || typeof payload.enabled !== 'boolean') {
        throw new Error('저장된 예약 정보를 확인할 수 없습니다.')
    }
    return payload
}


export async function deleteResearchSchedule(path: string, signal: AbortSignal): Promise<void> {
    const response = await fetch(path, {
        method: 'DELETE',
        headers: { 'X-Office-Action': 'research-schedule-delete' },
        signal,
    })
    await requireOk(response, '리서치 예약을 삭제하지 못했습니다.')
    if (response.status !== 204) throw new Error('예약 삭제 결과를 확인할 수 없습니다.')
}
