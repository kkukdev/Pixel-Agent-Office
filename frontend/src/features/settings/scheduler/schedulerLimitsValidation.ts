import { normalizedModelId, type ModelConfig, type ModelSettingsSnapshot } from '../model/modelSettingsValidation'


const MODEL_ID_PATTERN = /^[A-Za-z0-9][A-Za-z0-9._:/-]*$/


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

export type SchedulerLimits = {
    maxConcurrentTasks: number
    providerModelLimits: Record<string, Record<string, number>>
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

/** 전역·모델 한도를 검사하고 저장할 값과 정규화된 편집 행 구성 */
export function inspectSchedulerLimits(globalInput: string, rows: readonly ModelLimitDraftRow[]) {
    const parsedGlobal = parseIntegerInput(globalInput, 1)
    const rowsWithErrors = validateModelLimitRows(rows)
    if (!parsedGlobal.valid) return { parsedGlobal, rowsWithErrors, submission: null }

    const limitsByProvider = new Map<string, Map<string, number>>()
    const normalizedRows: ModelLimitDraftRow[] = []
    for (const [index, row] of rows.entries()) {
        const validation = rowsWithErrors[index]
        if (validation.modelError !== null || !validation.parsedLimit.valid) {
            return { parsedGlobal, rowsWithErrors, submission: null }
        }
        const providerLimits = limitsByProvider.get(row.provider) ?? new Map<string, number>()
        providerLimits.set(validation.canonicalId, validation.parsedLimit.value)
        limitsByProvider.set(row.provider, providerLimits)
        normalizedRows.push({ ...row, modelId: validation.canonicalId, limitInput: String(validation.parsedLimit.value) })
    }
    const limits: SchedulerLimits = {
        maxConcurrentTasks: parsedGlobal.value,
        providerModelLimits: Object.fromEntries(
            Array.from(limitsByProvider, ([provider, entries]) => [provider, Object.fromEntries(entries)]),
        ),
    }
    return { parsedGlobal, rowsWithErrors, submission: { limits, normalizedRows } }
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
