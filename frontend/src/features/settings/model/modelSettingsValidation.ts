/**
 * 모델 설정 화면 공통 타입·상수 및 입력값 검증 유틸리티
 */

export const MODEL_SETTINGS_PATH = '/api/model-settings'
export const CUSTOM_MODEL_OPTION = '__custom__'
export const MIN_MODEL_MAX_TOKENS = 128
export const MAX_MODEL_MAX_TOKENS = 131072

export const MODEL_ID_PATTERN = /^[A-Za-z0-9][A-Za-z0-9._:/-]*$/

export const MAX_TOKENS_PRESETS: readonly { value: number | null; label: string }[] = [
    { value: null, label: '기본값' },
    { value: 4096, label: '4,096' },
    { value: 8192, label: '8,192' },
    { value: 16384, label: '16,384' },
    { value: 32768, label: '32,768' },
]

export type ModelConfig = {
    provider: string
    model_id: string
    max_tokens?: number | null
}

export type RoleModelPair = {
    primary: ModelConfig
    fallback: ModelConfig | null
}

export type RoleSettings = {
    role_id: string
    label: string
    max_parallel_runs: number
    seat_count: number
    models: RoleModelPair
}

export type ProviderSettings = {
    provider_id: string
    label: string
    key_configured: boolean
    model_max_parallel_runs: Record<string, number>
}

export type ModelSettingsSnapshot = {
    max_concurrent_tasks: number
    providers: ProviderSettings[]
    roles: RoleSettings[]
}

export type ParsedMaxTokens =
    | { valid: true; value: number | null }
    | { valid: false; value: null; message: string }

export type ParsedInteger =
    | { valid: true; value: number }
    | { valid: false; value: null; message: string }

export type ModelLimitDraftRow = {
    key: string
    provider: string
    modelId: string
    limitInput: string
}

export type ModelLimitRowValidation = {
    canonicalId: string
    parsedLimit: ParsedInteger
    modelError: string | null
    limitError: string | null
}

/**
 * 공급자 규칙에 맞게 모델 ID 공백 제거 및 Gemini `models/` 접두사 정규화
 *
 * @param model 공급자와 모델 ID를 포함한 모델 객체
 * @returns 정규화된 모델 ID 문자열
 */
export function normalizedModelId(model: Pick<ModelConfig, 'provider' | 'model_id'>): string {
    const id = model.model_id.trim()
    return model.provider === 'gemini' ? id.replace(/^models\//, '') : id
}

/**
 * 저장된 `max_tokens` 값을 입력 필드 초안 문자열로 변환
 *
 * @param maxTokens 저장된 최대 출력 토큰 수
 * @returns 정수 문자열 또는 빈 문자열
 */
export function formatMaxTokensDraft(maxTokens: number | null | undefined): string {
    return typeof maxTokens === 'number' && Number.isInteger(maxTokens) ? String(maxTokens) : ''
}

/**
 * 선택 입력 `max_tokens` 문자열의 형식과 허용 범위 검증
 *
 * @param raw 사용자가 입력한 문자열
 * @returns 파싱 성공 여부와 정수/null 값 또는 오류 메시지
 */
export function parseMaxTokensInput(raw: string): ParsedMaxTokens {
    const trimmed = raw.trim()
    if (!trimmed) return { valid: true, value: null }

    if (!/^\d+$/.test(trimmed)) {
        return {
            valid: false,
            value: null,
            message: `${MIN_MODEL_MAX_TOKENS.toLocaleString()} ~ ${MAX_MODEL_MAX_TOKENS.toLocaleString()} 사이의 정수로 입력하거나 비워 두세요.`,
        }
    }

    const parsed = Number(trimmed)
    if (!Number.isSafeInteger(parsed) || parsed < MIN_MODEL_MAX_TOKENS || parsed > MAX_MODEL_MAX_TOKENS) {
        return {
            valid: false,
            value: null,
            message: `${MIN_MODEL_MAX_TOKENS.toLocaleString()} ~ ${MAX_MODEL_MAX_TOKENS.toLocaleString()} 범위로 입력해 주세요.`,
        }
    }

    return { valid: true, value: parsed }
}

/**
 * 역할의 주·예비 모델 ID와 최대 출력 토큰을 검증하고 저장 가능한 모델 쌍 반환
 *
 * @param primary 주 모델 초안
 * @param fallback 예비 모델 초안 또는 미사용 상태
 * @param primaryTokens 주 모델의 토큰 입력 검증 결과
 * @param fallbackTokens 예비 모델의 토큰 입력 검증 결과
 */
export function validateRoleModels(
    primary: ModelConfig,
    fallback: ModelConfig | null,
    primaryTokens: ParsedMaxTokens,
    fallbackTokens: ParsedMaxTokens,
) {
    const primaryId = normalizedModelId(primary)
    const fallbackId = fallback ? normalizedModelId(fallback) : ''
    const duplicate = fallback !== null && primary.provider === fallback.provider && primaryId !== '' && primaryId === fallbackId
    if (!primaryId || !primaryTokens.valid || duplicate || (fallback && (!fallbackId || !fallbackTokens.valid))) {
        return { primaryId, fallbackId, duplicate, models: null }
    }

    const models: RoleModelPair = {
        primary: { provider: primary.provider, model_id: primaryId, max_tokens: primaryTokens.value },
        fallback: fallback && { provider: fallback.provider, model_id: fallbackId, max_tokens: fallbackTokens.value },
    }
    return { primaryId, fallbackId, duplicate, models }
}


/**
 * 동시 실행 한도용 양의 정수 또는 0 이상 정수 입력값 검증
 *
 * @param raw 사용자가 입력한 숫자 문자열
 * @param min 허용 최솟값
 * @param max 허용 최댓값(선택)
 * @returns 파싱 성공 여부와 정수 값 또는 오류 메시지
 */
export function parseIntegerInput(raw: string, min: number, max?: number): ParsedInteger {
    const trimmed = raw.trim()
    if (!trimmed || !/^\d+$/.test(trimmed)) {
        return {
            valid: false,
            value: null,
            message: max !== undefined
                ? `${min} ~ ${max} 사이의 정수로 입력해 주세요.`
                : `${min} 이상의 정수로 입력해 주세요.`,
        }
    }

    const parsed = Number(trimmed)
    if (!Number.isSafeInteger(parsed) || parsed < min || (max !== undefined && parsed > max)) {
        return {
            valid: false,
            value: null,
            message: max !== undefined
                ? `${min} ~ ${max} 범위로 입력해 주세요.`
                : `${min} 이상으로 입력해 주세요.`,
        }
    }

    return { valid: true, value: parsed }
}

/**
 * 모델별 동시 실행 한도 편집 행의 형식·범위·공급자 내 중복 여부 일괄 검증
 *
 * @param rows 사용자가 편집 중인 모델별 한도 행 목록
 * @returns 각 행의 정규화 ID·파싱 결과·오류 메시지 목록
 */
export function validateModelLimitRows(rows: readonly ModelLimitDraftRow[]): ModelLimitRowValidation[] {
    const normalizedRowKeys = new Map<string, number>()
    const firstPass = rows.map((row) => {
        const canonicalId = normalizedModelId({ provider: row.provider, model_id: row.modelId })
        const parsedLimit = parseIntegerInput(row.limitInput, 0)
        let modelError: string | null = null
        if (!canonicalId) {
            modelError = '모델 ID를 입력해 주세요.'
        } else if (!MODEL_ID_PATTERN.test(canonicalId)) {
            modelError = '공백 없는 유효한 모델 ID를 입력해 주세요.'
        } else {
            const compositeKey = `${row.provider}::${canonicalId}`
            normalizedRowKeys.set(compositeKey, (normalizedRowKeys.get(compositeKey) ?? 0) + 1)
        }
        return { canonicalId, parsedLimit, modelError }
    })

    const duplicateKeys = new Set(
        Array.from(normalizedRowKeys.entries())
            .filter(([, count]) => count > 1)
            .map(([compositeKey]) => compositeKey),
    )

    return rows.map((row, index) => {
        const validation = firstPass[index]
        const compositeKey = `${row.provider}::${validation.canonicalId}`
        const modelError = validation.modelError
            ?? (duplicateKeys.has(compositeKey) ? '같은 공급자에 중복된 모델 ID가 있습니다.' : null)
        const limitError = validation.parsedLimit.valid ? null : validation.parsedLimit.message
        return {
            ...validation,
            modelError,
            limitError,
        }
    })
}

/**
 * 전역·역할·모델별 한도 중 실제 적용되는 동시 실행 상한 계산
 *
 * @param settings 현재 모델 설정 스냅샷
 * @param roleMaxParallelRuns 대상 역할의 동시 실행 한도
 * @param model 평가 대상 모델 설정
 * @returns 최종 적용 상한과 모델 개별 한도 값
 */
export function resolveEffectiveModelLimit(
    settings: ModelSettingsSnapshot,
    roleMaxParallelRuns: number,
    model: ModelConfig,
): { effective: number; modelSpecific: number | null } {
    const limits = settings.providers.find(
        (provider) => provider.provider_id === model.provider,
    )?.model_max_parallel_runs ?? {}
    const modelId = normalizedModelId(model)
    const modelSpecific = Object.hasOwn(limits, modelId) ? limits[modelId] : null
    const configured = modelSpecific ?? settings.max_concurrent_tasks
    return {
        effective: Math.min(configured, roleMaxParallelRuns, settings.max_concurrent_tasks),
        modelSpecific,
    }
}
