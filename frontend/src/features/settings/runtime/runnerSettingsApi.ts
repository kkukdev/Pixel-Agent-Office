/** 관리용 실행기 목록과 공급자별 등록 설정 API 계약 */

import { requestJson, requestVoid } from '../../../shared/api/apiClient'
import type { RuntimeKind } from './runtimeApi'

export type SubscriptionKind = Extract<RuntimeKind, 'codex_cli' | 'antigravity_cli'>

export const runnerStates = {
    unregistered: '미등록',
    legacy: '기존 단일 실행기',
    connection_error: '연결 확인 필요',
    login_required: '계정 로그인 대기',
    authenticated: '계정 로그인 확인',
    unknown: '계정 상태 미확인',
}

export interface RunnerSettings {
    runtime: SubscriptionKind
    candidates: string[]
    runner_id: string | null
    status: keyof typeof runnerStates
}

export type AntigravityAccountStatus = Extract<RunnerSettings['status'],
    'login_required' | 'authenticated' | 'unknown' | 'connection_error'>

/** 서버가 등록 화면에 공개하는 실행기 식별자 형식 검증 */
function isRunnerId(value: unknown): value is string {
    return typeof value === 'string' && /^[a-z0-9][a-z0-9-]{0,63}$/.test(value)
}

/** 내부 자격 증명 없이 공급자·실행기 식별자·상태 응답의 형식 검증 */
function isRunnerSettings(value: unknown): value is RunnerSettings {
    if (!value || typeof value !== 'object') return false
    const item = value as Partial<RunnerSettings>
    return (item.runtime === 'codex_cli' || item.runtime === 'antigravity_cli')
        && (item.runner_id === null || isRunnerId(item.runner_id))
        && (typeof item.status === 'string' && Object.hasOwn(runnerStates, item.status))
        && Array.isArray(item.candidates) && item.candidates.every(isRunnerId)
}

/** 운영자 허용 실행기와 현재 연결·로그인 상태 조회 */
export async function readRunnerSettings(signal: AbortSignal): Promise<RunnerSettings[]> {
    const data = await requestJson<unknown>('/api/runtime/runners', {
        signal, fallbackMessage: '실행기 등록 상태를 확인하지 못했습니다.',
    })
    if (!Array.isArray(data) || data.length !== 2 || !data.every(isRunnerSettings)
        || new Set(data.map((item) => item.runtime)).size !== 2) {
        throw new Error('실행기 설정 응답 형식을 확인해 주세요.')
    }
    return data
}

/** 로그인·로그아웃은 CLI에서 처리한 뒤 현재 Antigravity 실행기 상태만 확인 */
export async function readAntigravityAccountStatus(runnerId: string, signal: AbortSignal): Promise<AntigravityAccountStatus> {
    const query = new URLSearchParams({ runner_id: runnerId })
    const result = await requestJson<{ status?: unknown }>('/api/runtime/runners/antigravity/account?' + query, {
        signal, fallbackMessage: 'Antigravity의 Google 로그인 상태를 확인하지 못했습니다.',
    })
    const status = result?.status
    if (status !== 'login_required' && status !== 'authenticated' && status !== 'unknown' && status !== 'connection_error') {
        throw new Error('Antigravity 로그인 상태 응답을 확인해 주세요.')
    }
    return status
}

/** 실행기 ID를 등록하거나 해제하고 조회 이후의 다른 변경을 보호 */
export async function saveRunnerBinding(
    runtime: SubscriptionKind, runnerId: string | null, expected: string | null, signal: AbortSignal,
): Promise<void> {
    await requestVoid('/api/runtime/runners/' + runtime, {
        method: 'PUT', action: 'runtime-runner-update', jsonBody: { runner_id: runnerId, expected },
        expectedStatus: 204, signal, fallbackMessage: '실행기 등록 설정을 저장하지 못했습니다.',
    })
}
