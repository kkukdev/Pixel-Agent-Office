/** 설정·작업 화면의 런타임 조회 계약 및 공개 상태 표시 문구 */

import { requestJson } from '../../../shared/api/apiClient'

export type RuntimeKind = 'api' | 'codex_cli' | 'antigravity_cli' | 'fixture'
export type RuntimeCapability = 'text' | 'workspace_read'
export type RuntimeMode = 'legacy' | 'manual' | 'automatic'
export type AntigravityEffort = 'low' | 'medium' | 'high' | 'xhigh'
export interface AntigravityOptions {
    model_id: string
    effort: AntigravityEffort | null
}

export interface AntigravityModel {
    model_id: string
    efforts: AntigravityEffort[]
}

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
    antigravity?: AntigravityOptions | null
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

export const antigravityEffortLabels: Record<AntigravityEffort, string> = {
    low: 'Low',
    medium: 'Medium',
    high: 'High',
    xhigh: 'Extra',
}

/** 모델 식별자에 쓰이는 표시 이름 반환 */
export function antigravityModelLabel(modelId: string): string {
    if (modelId === 'gemini-helium') return 'Gemini Helium'
    if (modelId === 'gemini-4-neon') return 'Gemini Neon'
    return modelId
}

/** 공급자 기본값과 명시적으로 고른 추론 강도의 표시 이름 반환 */
export function antigravityEffortLabel(effort: AntigravityOptions['effort']): string {
    return effort === null ? '모델 기본값' : antigravityEffortLabels[effort]
}

/** 공개 설정에서 허용하는 강도 값인지 확인 */
function isAntigravityEffort(value: unknown): value is AntigravityEffort {
    return typeof value === 'string' && Object.hasOwn(antigravityEffortLabels, value)
}

/** 계정 모델 식별자와 선택 가능 강도 목록 응답 검증 */
function isAntigravityModel(value: unknown): value is AntigravityModel {
    if (!value || typeof value !== 'object') return false
    const { model_id, efforts } = value as Partial<AntigravityModel>
    return typeof model_id === 'string' && model_id.length > 0
        && Array.isArray(efforts) && efforts.every(isAntigravityEffort)
}

/** 저장된 프로필 옵션 구조 검증 */
function isAntigravityOptions(value: unknown): value is AntigravityOptions {
    if (!value || typeof value !== 'object') return false
    const { model_id, effort } = value as Partial<AntigravityOptions>
    return typeof model_id === 'string' && model_id.length > 0 && (effort === null || isAntigravityEffort(effort))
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
    const { ready, capability, antigravity, runtime } = value as RuntimeProfileStatus
    return (ready === null || typeof ready === 'boolean') && (capability === 'text' || capability === 'workspace_read')
        && (antigravity == null || (runtime === 'antigravity_cli' && isAntigravityOptions(antigravity)))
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

/** 로그인한 계정에서 실행기가 지원하는 모델과 강도 조회 */
export async function readAntigravityModels(signal: AbortSignal): Promise<AntigravityModel[]> {
    const data = await requestJson<{ models?: unknown }>('/api/runtime/antigravity/models', {
        signal,
        fallbackMessage: 'Antigravity 모델을 조회하지 못했습니다.',
    })
    if (!Array.isArray(data?.models) || !data.models.every(isAntigravityModel)) {
        throw new Error('Antigravity 모델 목록 응답 형식을 확인해 주세요.')
    }
    return data.models
}

/** 기존 선택을 함께 보내 충돌 여부를 확인한 뒤 저장된 옵션과 준비 상태 반환 */
export async function saveAntigravityProfile(
    profileId: string, selection: AntigravityOptions, expected: AntigravityOptions | null, signal: AbortSignal,
): Promise<RuntimeProfileStatus> {
    const data = await requestJson<unknown>('/api/runtime/profiles/' + encodeURIComponent(profileId) + '/antigravity', {
        method: 'PUT',
        action: 'runtime-antigravity-update',
        jsonBody: { selection, expected },
        signal,
        fallbackMessage: 'Antigravity 실행 설정을 저장하지 못했습니다.',
    })
    if (!isRuntimeProfileStatus(data) || data.profile_id !== profileId || data.runtime !== 'antigravity_cli'
        || data.antigravity?.model_id !== selection.model_id || data.antigravity.effort !== selection.effort) {
        throw new Error('저장된 Antigravity 설정을 확인할 수 없습니다.')
    }
    return data
}
