/** 웹 검색 설정 타입·프리셋 상수 및 정책 예산 검증 유틸리티 */

export const SEARCH_SETTINGS_PATH = '/api/search-settings'

export type SearchProviderId = 'tavily' | 'brave'
export type WebSearchMode = 'auto' | 'on' | 'off'

export interface SearchProviderInfo {
    provider_id: SearchProviderId
    label: string
    key_configured: boolean
}

export interface RoleSearchPolicy {
    role_id: string
    label: string
    default_mode: WebSearchMode
}

export interface SearchSettingsSnapshot {
    providers: SearchProviderInfo[]
    provider_order: SearchProviderId[]
    max_results: number
    timeout_seconds: number
    extract_enabled: boolean
    extract_max_urls: number
    extract_max_chars_per_url: number
    extract_total_max_chars: number
    max_rounds: number
    max_total_queries: number
    max_pipeline_seconds: number
    roles: RoleSearchPolicy[]
}

export interface SearchTestResult {
    provider_id: SearchProviderId
    result_count: number
    elapsed_ms: number
    sample_titles: string[]
}

export interface SearchPolicyDraft {
    primaryProvider: SearchProviderId
    maxResults: number
    timeoutSeconds: number
    extractEnabled: boolean
    extractMaxUrls: number
    extractMaxCharsPerUrl: number
    extractTotalMaxChars: number
    maxRounds: number
    maxTotalQueries: number
    maxPipelineSeconds: number
    roleDefaults: Record<string, WebSearchMode>
}

export interface SearchPolicyPayload {
    provider_order: SearchProviderId[]
    max_results: number
    timeout_seconds: number
    extract_enabled: boolean
    extract_max_urls: number
    extract_max_chars_per_url: number
    extract_total_max_chars: number
    max_rounds: number
    max_total_queries: number
    max_pipeline_seconds: number
    role_defaults: Record<string, WebSearchMode>
}

export interface SearchPolicyErrors {
    basic?: string
    extract?: string
    multiRound?: string
    roles?: string
}

export type SearchPolicyValidation =
    | { valid: true; payload: SearchPolicyPayload; errors: SearchPolicyErrors }
    | { valid: false; payload: null; errors: SearchPolicyErrors }

export const MAX_RESULTS_PRESETS = [3, 5, 8, 10] as const
export const TIMEOUT_PRESETS = [5, 10, 15, 20] as const
export const EXTRACT_MAX_URLS_PRESETS = [1, 2, 3, 5] as const
export const EXTRACT_CHARS_PER_URL_PRESETS = [1500, 3000, 5000] as const
export const EXTRACT_TOTAL_CHARS_PRESETS = [6000, 10000, 16000] as const
export const MAX_ROUNDS_PRESETS = [1, 2, 3] as const
export const MAX_TOTAL_QUERIES_PRESETS = [3, 6, 8, 10] as const
export const MAX_PIPELINE_SECONDS_PRESETS = [60, 90, 120, 180] as const
export const SEARCH_MODE_OPTIONS: readonly { value: WebSearchMode; label: string }[] = [
    { value: 'on', label: '항상' },
    { value: 'auto', label: '자동' },
    { value: 'off', label: '끄기' },
]

export const DEFAULT_SEARCH_POLICY_DRAFT: SearchPolicyDraft = {
    primaryProvider: 'tavily',
    maxResults: 5,
    timeoutSeconds: 10,
    extractEnabled: true,
    extractMaxUrls: 3,
    extractMaxCharsPerUrl: 3000,
    extractTotalMaxChars: 10000,
    maxRounds: 2,
    maxTotalQueries: 6,
    maxPipelineSeconds: 90,
    roleDefaults: {},
}

const VALID_MODES = new Set<string>(['auto', 'on', 'off'])


/** 정수가 지정 범위 안에 포함되는지 검사 */
function isIntegerInRange(value: number, min: number, max: number): boolean {
    return Number.isInteger(value) && value >= min && value <= max
}

/** 우선 공급자 기준으로 전체 검색 공급자 순서 배열 구성 */
export function buildProviderOrder(primaryProvider: SearchProviderId): SearchProviderId[] {
    return primaryProvider === 'tavily' ? ['tavily', 'brave'] : ['brave', 'tavily']
}

/** 서버 스냅샷을 정책 편집 초안 객체로 변환 */
export function createSearchPolicyDraft(snapshot: SearchSettingsSnapshot): SearchPolicyDraft {
    return {
        primaryProvider: snapshot.provider_order[0] === 'brave' ? 'brave' : 'tavily',
        maxResults: snapshot.max_results,
        timeoutSeconds: snapshot.timeout_seconds,
        extractEnabled: snapshot.extract_enabled,
        extractMaxUrls: snapshot.extract_max_urls,
        extractMaxCharsPerUrl: snapshot.extract_max_chars_per_url,
        extractTotalMaxChars: snapshot.extract_total_max_chars,
        maxRounds: snapshot.max_rounds ?? 2,
        maxTotalQueries: snapshot.max_total_queries ?? 6,
        maxPipelineSeconds: snapshot.max_pipeline_seconds ?? 90,
        roleDefaults: Object.fromEntries(snapshot.roles.map((role) => [role.role_id, role.default_mode])),
    }
}

/**
 * 웹 검색 정책 초안의 범위·예산 교차 조건 검증 및 저장 요청 본문 구성
 *
 * @param draft 편집 중인 웹 검색 정책 초안
 * @returns 검증 성공 시 저장용 payload, 실패 시 섹션별 오류 메시지
 */
export function validateSearchPolicyDraft(draft: SearchPolicyDraft): SearchPolicyValidation {
    const errors: SearchPolicyErrors = {}

    if (draft.primaryProvider !== 'tavily' && draft.primaryProvider !== 'brave') {
        errors.basic = '지원하는 기본 검색 공급자를 선택해 주세요.'
    } else if (!isIntegerInRange(draft.maxResults, 1, 10)) {
        errors.basic = '쿼리당 최대 결과 수는 1 ~ 10 사이의 정수여야 합니다.'
    } else if (!isIntegerInRange(draft.timeoutSeconds, 3, 30)) {
        errors.basic = '검색 제한 시간은 3 ~ 30초 사이의 정수여야 합니다.'
    }

    if (!isIntegerInRange(draft.extractMaxUrls, 1, 5)) {
        errors.extract = '최대 추출 URL 수는 1 ~ 5 사이의 정수여야 합니다.'
    } else if (!isIntegerInRange(draft.extractMaxCharsPerUrl, 500, 8000)) {
        errors.extract = 'URL당 본문 최대 길이는 500 ~ 8,000자 범위여야 합니다.'
    } else if (!isIntegerInRange(draft.extractTotalMaxChars, 2000, 24000)) {
        errors.extract = '전체 본문 총량 예산은 2,000 ~ 24,000자 범위여야 합니다.'
    } else if (draft.extractTotalMaxChars < draft.extractMaxCharsPerUrl) {
        errors.extract = '전체 본문 총량 예산은 URL당 본문 최대 길이 이상이어야 합니다.'
    }

    if (!isIntegerInRange(draft.maxRounds, 1, 3)) {
        errors.multiRound = '최대 재검색 회전 수는 1 ~ 3 사이의 정수여야 합니다.'
    } else if (!isIntegerInRange(draft.maxTotalQueries, 1, 10)) {
        errors.multiRound = '작업당 총 쿼리 상한은 1 ~ 10 사이의 정수여야 합니다.'
    } else if (!isIntegerInRange(draft.maxPipelineSeconds, 20, 240)) {
        errors.multiRound = '조사 파이프라인 시간 예산은 20 ~ 240초 범위여야 합니다.'
    } else if (draft.maxTotalQueries < draft.maxRounds) {
        errors.multiRound = '작업당 총 쿼리 상한은 최대 재검색 회전 수 이상이어야 합니다.'
    }

    for (const mode of Object.values(draft.roleDefaults)) {
        if (!VALID_MODES.has(mode)) {
            errors.roles = '유효한 역할별 웹 검색 모드(항상·자동·끄기)를 선택해 주세요.'
            break
        }
    }

    if (errors.basic || errors.extract || errors.multiRound || errors.roles) {
        return { valid: false, payload: null, errors }
    }

    return {
        valid: true,
        errors,
        payload: {
            provider_order: buildProviderOrder(draft.primaryProvider),
            max_results: draft.maxResults,
            timeout_seconds: draft.timeoutSeconds,
            extract_enabled: draft.extractEnabled,
            extract_max_urls: draft.extractMaxUrls,
            extract_max_chars_per_url: draft.extractMaxCharsPerUrl,
            extract_total_max_chars: draft.extractTotalMaxChars,
            max_rounds: draft.maxRounds,
            max_total_queries: draft.maxTotalQueries,
            max_pipeline_seconds: draft.maxPipelineSeconds,
            role_defaults: { ...draft.roleDefaults },
        },
    }
}

/** 저장 완료된 검색 정책을 현재 설정 스냅샷에 반영 */
export function applyPolicyToSnapshot(
    snapshot: SearchSettingsSnapshot,
    payload: SearchPolicyPayload,
): SearchSettingsSnapshot {
    return {
        ...snapshot,
        provider_order: payload.provider_order,
        max_results: payload.max_results,
        timeout_seconds: payload.timeout_seconds,
        extract_enabled: payload.extract_enabled,
        extract_max_urls: payload.extract_max_urls,
        extract_max_chars_per_url: payload.extract_max_chars_per_url,
        extract_total_max_chars: payload.extract_total_max_chars,
        max_rounds: payload.max_rounds,
        max_total_queries: payload.max_total_queries,
        max_pipeline_seconds: payload.max_pipeline_seconds,
        roles: snapshot.roles.map((role) => ({
            ...role,
            default_mode: payload.role_defaults[role.role_id] ?? role.default_mode,
        })),
    }
}
