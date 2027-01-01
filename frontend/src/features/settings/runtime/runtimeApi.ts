/** 설정·작업 화면의 런타임 조회 계약 및 공개 상태 표시 문구 */

import { requestJson } from '../../../shared/api/apiClient'

export type RuntimeKind = 'api' | 'codex_cli' | 'antigravity_cli' | 'fixture'
export type RuntimeCapability = 'text' | 'workspace_read'
export type RuntimeMode = 'legacy' | 'manual' | 'automatic'
export type SubscriptionProvider = 'codex' | 'antigravity'
export interface SubscriptionOptions {
    model_id: string
    effort: string | null
}

export interface SubscriptionModel {
    model_id: string
    efforts: string[]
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
    antigravity?: SubscriptionOptions | null
    codex?: SubscriptionOptions | null
    subscription?: ProfileSubscriptionStatus | null
}

interface ProfileSubscriptionStatus {
    connection: 'unregistered' | 'connected' | 'connection_error'
    account: 'authenticated' | 'login_required' | 'pending' | 'expired' | 'unknown'
    paid_plan_verified: boolean
    credits_blocked: boolean
    quota: 'available' | 'exhausted' | 'unknown'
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

const antigravityEffortLabels = new Map([
    ['low', 'Low'], ['medium', 'Medium'], ['high', 'High'], ['xhigh', 'Extra'],
])

export const subscriptionLabels: Record<SubscriptionProvider, string> = {
    codex: 'Codex',
    antigravity: 'Antigravity',
}

/** 모델 식별자에 쓰이는 표시 이름 반환 */
export function subscriptionModelLabel(provider: SubscriptionProvider, modelId: string): string {
    if (provider === 'codex') return modelId
    if (modelId === 'gemini-helium') return 'Gemini Helium'
    if (modelId === 'gemini-4-neon') return 'Gemini Neon'
    return modelId
}

/** 공급자 기본값과 명시적으로 고른 추론 강도의 표시 이름 반환 */
export function subscriptionEffortLabel(provider: SubscriptionProvider, effort: string | null): string {
    if (effort === null) return '모델 기본값'
    return provider === 'antigravity' ? antigravityEffortLabels.get(effort) ?? effort : effort
}

/** 공개 설정에서 허용하는 강도 값인지 확인 */
function isSubscriptionEffort(provider: SubscriptionProvider, value: unknown): value is string {
    return typeof value === 'string' && (provider === 'codex'
        ? /^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$/.test(value) : antigravityEffortLabels.has(value))
}

/** Codex의 공식 선택 ID와 기존 Antigravity 모델 식별자 계약 구분 */
function isSubscriptionModelId(provider: SubscriptionProvider, value: unknown): value is string {
    return typeof value === 'string' && (provider === 'codex' ? /^[A-Za-z0-9][A-Za-z0-9._:/-]{0,95}$/.test(value) : value.length > 0)
}

/** 계정 모델 식별자와 선택 가능 강도 목록 응답 검증 */
function isSubscriptionModel(provider: SubscriptionProvider, value: unknown): value is SubscriptionModel {
    if (!value || typeof value !== 'object') return false
    const { model_id, efforts } = value as Partial<SubscriptionModel>
    return isSubscriptionModelId(provider, model_id) && Array.isArray(efforts)
        && efforts.every((effort) => isSubscriptionEffort(provider, effort))
}

/** 저장된 프로필 옵션 구조 검증 */
function isSubscriptionOptions(provider: SubscriptionProvider, value: unknown): value is SubscriptionOptions {
    if (!value || typeof value !== 'object') return false
    const { model_id, effort } = value as Partial<SubscriptionOptions>
    return isSubscriptionModelId(provider, model_id) && (effort === null || isSubscriptionEffort(provider, effort))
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

/** 계정 연결과 실행 승인 상태를 분리하여 선택 및 설정 화면에 동일하게 표시 */
export function describeRuntimeProfileStatus(profile: RuntimeProfileStatus): string {
    const subscription = profile.subscription
    if (subscription?.connection === 'unregistered') return '실행기 미등록'
    if (subscription?.connection === 'connection_error') return '실행기 연결 확인 필요'
    if (subscription?.account === 'pending') return '계정 인증 중'
    if (subscription?.account === 'expired') return '계정 인증 만료'
    if (subscription?.account === 'login_required') return '계정 로그인 필요'
    if (profile.ready === true) return '실행 준비 완료'
    if (profile.ready === null) return '공급자 & API 키 탭에서 확인'
    if (subscription?.account === 'authenticated' && profile.error_code === 'authentication') return '개인 유료 플랜 확인 필요'
    if (subscription?.account === 'authenticated' && profile.error_code === 'configuration') return '로그인 완료 · 실행 조건 미확인'
    return describeRuntimeError(profile.runtime, profile.error_code)
}

/** 갱신 시각과 실제 기본 포함량 재확인을 구분하여 표시 */
export function describeQuotaReset(resetAt: number | null) {
    if (resetAt === null) return null
    return '공급자 한도 갱신 시각 ' + new Date(resetAt * 1000).toLocaleString()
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
    const { ready, capability, antigravity, codex, runtime, subscription } = value as RuntimeProfileStatus
    return (ready === null || typeof ready === 'boolean') && (capability === 'text' || capability === 'workspace_read')
        && (antigravity == null || (runtime === 'antigravity_cli' && isSubscriptionOptions('antigravity', antigravity)))
        && (codex == null || (runtime === 'codex_cli' && isSubscriptionOptions('codex', codex)))
        && (subscription == null || ((runtime === 'codex_cli' || runtime === 'antigravity_cli') && isProfileSubscriptionStatus(subscription)))
}

/** API에서 허용한 연결·계정·포함량 상태와 확인 플래그 형식 검증 */
function isProfileSubscriptionStatus(value: unknown): value is ProfileSubscriptionStatus {
    if (!value || typeof value !== 'object') return false
    const status = value as ProfileSubscriptionStatus
    return ['unregistered', 'connected', 'connection_error'].includes(status.connection)
        && ['authenticated', 'login_required', 'pending', 'expired', 'unknown'].includes(status.account)
        && ['available', 'exhausted', 'unknown'].includes(status.quota)
        && typeof status.paid_plan_verified === 'boolean' && typeof status.credits_blocked === 'boolean'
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
export async function readSubscriptionModels(provider: SubscriptionProvider, signal: AbortSignal): Promise<SubscriptionModel[]> {
    const label = subscriptionLabels[provider]
    const data = await requestJson<{ models?: unknown }>('/api/runtime/' + provider + '/models', {
        signal,
        fallbackMessage: label + ' 모델을 조회하지 못했습니다.',
    })
    if (!Array.isArray(data?.models) || !data.models.every((model) => isSubscriptionModel(provider, model))) {
        throw new Error(label + ' 모델 목록 응답 형식을 확인해 주세요.')
    }
    return data.models
}

/** 기존 선택을 함께 보내 충돌 여부를 확인한 뒤 저장된 옵션과 준비 상태 반환 */
export async function saveSubscriptionProfile(
    provider: SubscriptionProvider, profileId: string, selection: SubscriptionOptions, expected: SubscriptionOptions | null,
    signal: AbortSignal,
): Promise<RuntimeProfileStatus> {
    const label = subscriptionLabels[provider]
    const data = await requestJson<unknown>('/api/runtime/profiles/' + encodeURIComponent(profileId) + '/' + provider, {
        method: 'PUT',
        action: 'runtime-' + provider + '-update',
        jsonBody: { selection, expected },
        signal,
        fallbackMessage: label + ' 실행 설정을 저장하지 못했습니다.',
    })
    if (!isRuntimeProfileStatus(data) || data.profile_id !== profileId || data.runtime !== provider + '_cli'
        || data[provider]?.model_id !== selection.model_id || data[provider].effort !== selection.effort) {
        throw new Error('저장된 ' + label + ' 설정을 확인할 수 없습니다.')
    }
    return data
}
