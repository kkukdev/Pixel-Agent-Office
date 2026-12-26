/** 설정·작업 화면의 런타임 조회 계약 및 공개 상태 표시 문구 */

import { requestJson } from '../../../shared/api/apiClient'

export type RuntimeKind = 'api' | 'codex_cli' | 'antigravity_cli' | 'fixture'
export type RuntimeCapability = 'text' | 'workspace_read'
export type RuntimeMode = 'legacy' | 'manual' | 'automatic'
export type RuntimeCommandInput = {
    mode: Exclude<RuntimeMode, 'legacy'>
    capability: RuntimeCapability
    profile_id?: string
}

export interface RuntimeProfileStatus {
    profile_id: string
    runtime: RuntimeKind
    capability: RuntimeCapability
    ready: boolean | null
    error_code: string | null
    quota_reset_at: number | null
}

export interface RuntimeProjectOptions {
    project_id: string
    allowed_profiles: string[]
    automatic: Partial<Record<RuntimeCapability, string>>
}

export interface RuntimeCatalog {
    profiles: RuntimeProfileStatus[]
    projects: RuntimeProjectOptions[]
}

export interface TaskRuntimeStatus {
    mode: RuntimeMode
    profile_id: string
    runtime: RuntimeKind
    status: 'queued' | 'reserved' | 'running' | 'completed' | 'failed' | 'cancelled' | 'timed_out'
    error_code: string | null
    quota_reset_at: number | null
}

export const runtimeLabels: Record<RuntimeKind, string> = {
    api: 'API 모델',
    codex_cli: 'Codex CLI',
    antigravity_cli: 'Antigravity CLI',
    fixture: '테스트 실행기',
}

const runtimeStates = new Set(['queued', 'reserved', 'running', 'completed', 'failed', 'cancelled', 'timed_out'])
const runtimeErrors = new Map([
    ['authentication', '유료 구독 계정 로그인 확인 필요'],
    ['configuration', '실행기 연결 또는 런타임 설정 확인 필요'],
    ['connection', '실행기에 연결할 수 없음'],
    ['credits_not_blocked', '추가 크레딧 차단 확인 필요'],
    ['execution_failed', '실행 실패'],
    ['invalid_request', '실행 요청 형식 오류'],
    ['invalid_response', '실행기 응답 확인 실패'],
    ['permission_denied', '작업 공간 읽기 권한 없음'],
    ['rate_limit', '호출 빈도 제한'],
    ['subscription_limit', '구독 한도 소진'],
    ['timeout', '실행 시간 초과'],
    ['upstream', '공급자 응답 오류'],
])

/** 정규화 오류를 인증 방식에 맞는 사용자 문구로 표시 */
export function describeRuntimeError(runtime: RuntimeKind, code: string | null) {
    if (code === 'authentication' && runtime === 'api') return '공급자 API 키 확인 필요'
    return runtimeErrors.get(code ?? '') ?? '실행 상태를 확인해 주세요.'
}

/** 공급자가 알려준 한도 갱신 시각을 브라우저 현지 시각으로 표시 */
export function formatQuotaReset(errorCode: string | null, resetAt: number | null) {
    if (errorCode !== 'subscription_limit' || resetAt === null) return null
    return new Date(resetAt * 1000).toLocaleString()
}

/** 공개 상태에 들어가는 프로필·종류·오류·선택적 일정 검증 */
function isRuntimeStatus(value: unknown): value is Pick<TaskRuntimeStatus, 'profile_id' | 'runtime' | 'error_code' | 'quota_reset_at'> {
    if (!value || typeof value !== 'object') return false
    const status = value as Partial<TaskRuntimeStatus>
    return typeof status.profile_id === 'string'
        && typeof status.runtime === 'string' && Object.hasOwn(runtimeLabels, status.runtime)
        && (status.error_code === null || typeof status.error_code === 'string')
        && (status.quota_reset_at === null || (typeof status.quota_reset_at === 'number'
            && Number.isSafeInteger(status.quota_reset_at) && status.quota_reset_at > 0 && status.quota_reset_at <= 253402300799))
}

/** 작업 상세의 실행 및 선택 상태 형식 검증 */
export function isTaskRuntimeStatus(value: unknown): value is TaskRuntimeStatus {
    if (!isRuntimeStatus(value)) return false
    const { mode, status } = value as TaskRuntimeStatus
    return ['legacy', 'manual', 'automatic'].includes(mode) && runtimeStates.has(status)
}

/** 카탈로그에 표시할 프로필 상태 검증 */
function isRuntimeProfileStatus(value: unknown): value is RuntimeProfileStatus {
    if (!isRuntimeStatus(value)) return false
    const { ready, capability } = value as RuntimeProfileStatus
    return (ready === null || typeof ready === 'boolean') && (capability === 'text' || capability === 'workspace_read')
}

/** 서버에서 허용한 프로젝트와 기능별 선택지 검증 */
function isRuntimeProjectOptions(value: unknown): value is RuntimeProjectOptions {
    if (!value || typeof value !== 'object') return false
    const project = value as Partial<RuntimeProjectOptions>
    const automatic = project.automatic
    return typeof project.project_id === 'string'
        && Array.isArray(project.allowed_profiles) && project.allowed_profiles.every((id) => typeof id === 'string')
        && !!automatic && typeof automatic === 'object'
        && Object.entries(automatic).every(([key, id]) => (key === 'text' || key === 'workspace_read') && typeof id === 'string')
}

/** 역할이 지정되면 접근 가능한 프로젝트 규칙을 함께 조회 */
export async function readRuntimeCatalog(roleId: string | undefined, signal: AbortSignal): Promise<RuntimeCatalog> {
    const query = roleId ? '?' + new URLSearchParams({ role_id: roleId }).toString() : ''
    const data = await requestJson<Partial<RuntimeCatalog>>('/api/runtime/profiles' + query, {
        signal,
        fallbackMessage: '런타임 상태를 불러오지 못했습니다.',
    })
    if (!Array.isArray(data?.profiles) || !data.profiles.every(isRuntimeProfileStatus)
        || !Array.isArray(data.projects) || !data.projects.every(isRuntimeProjectOptions)) {
        throw new Error('런타임 상태 응답 형식을 확인해 주세요.')
    }
    return { profiles: data.profiles, projects: data.projects }
}
