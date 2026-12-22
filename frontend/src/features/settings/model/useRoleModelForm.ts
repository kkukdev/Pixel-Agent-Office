import { useEffect, useRef, useState } from 'react'

import { getErrorMessage } from '../../../shared/api/apiClient'
import { classifyClientError, logClientEvent } from '../../../shared/log/clientLog'
import { saveRoleModels, testProviderModel } from './modelSettingsApi'
import {
    formatMaxTokensDraft,
    normalizedModelId,
    parseMaxTokensInput,
    validateRoleModels,
    type ModelConfig,
    type ParsedMaxTokens,
    type RoleModelPair,
    type RoleSettings,
} from './modelSettingsValidation'
import type { RunModelSettingsRequest } from './useModelSettingsRequest'


/** 역할별 모델 입력 초안, 응답 확인 및 저장 피드백 관리 */
export function useRoleModelForm(
    role: RoleSettings,
    disabled: boolean,
    runRequest: RunModelSettingsRequest,
    onSaved: (models: RoleModelPair) => void,
) {
    const [primary, setPrimary] = useState(role.models.primary)
    const [fallback, setFallback] = useState(role.models.fallback)
    const [primaryMaxTokensInput, setPrimaryMaxTokensInput] = useState(
        () => formatMaxTokensDraft(role.models.primary.max_tokens),
    )
    const [fallbackMaxTokensInput, setFallbackMaxTokensInput] = useState(
        () => formatMaxTokensDraft(role.models.fallback?.max_tokens),
    )
    const [saving, setSaving] = useState(false)
    const [testingSlot, setTestingSlot] = useState<'primary' | 'fallback' | null>(null)
    const [feedback, setFeedback] = useState<{ error: boolean; text: string } | null>(null)
    const [testFeedback, setTestFeedback] = useState<{
        slot: 'primary' | 'fallback'
        error: boolean
        text: string
    } | null>(null)

    const probe = useRef<AbortController | null>(null)
    const primaryMaxTokens = parseMaxTokensInput(primaryMaxTokensInput)
    const fallbackMaxTokens = fallback
        ? parseMaxTokensInput(fallbackMaxTokensInput)
        : ({ valid: true, value: null } as const)
    const { primaryId, fallbackId, duplicate, models } = validateRoleModels(
        primary, fallback, primaryMaxTokens, fallbackMaxTokens,
    )

    // 역할이나 하위 탭을 떠나면 응답 테스트만 취소하고 진행 중인 저장은 완료까지 유지
    useEffect(() => () => probe.current?.abort(), [])

    /** 주 모델 교체 및 공급자 변경 시 토큰 입력 초기화 */
    function changePrimary(model: ModelConfig | null, resetMaxTokens?: boolean) {
        if (!model) return
        setPrimary(model)
        if (resetMaxTokens) setPrimaryMaxTokensInput('')
    }

    /** 예비 모델 교체·해제와 공급자 변경 시 토큰 입력 초기화 */
    function changeFallback(model: ModelConfig | null, resetMaxTokens?: boolean) {
        setFallback(model)
        if (!model || resetMaxTokens) setFallbackMaxTokensInput('')
    }

    /** 유효한 슬롯의 응답을 확인하고 같은 폼에 속한 결과만 표시 */
    async function test(slot: 'primary' | 'fallback', model: ModelConfig, parsedMaxTokens: ParsedMaxTokens) {
        const modelId = normalizedModelId(model)
        if (!modelId || !parsedMaxTokens.valid || disabled) return
        const lifetime = new AbortController()
        await runRequest(async (signal) => {
            probe.current = lifetime
            setTestingSlot(slot)
            setTestFeedback(null)
            const startedAt = performance.now()
            try {
                await testProviderModel(model.provider, modelId, parsedMaxTokens.value, signal)
                if (signal.aborted) return
                logClientEvent('role_model_tested', {
                    area: 'settings',
                    action: slot,
                    roleId: role.role_id,
                    provider: model.provider,
                    modelId,
                    status: 'ok',
                    elapsedMs: Math.round(performance.now() - startedAt),
                })
                const tokenNote = parsedMaxTokens.value !== null
                    ? ` · max_tokens ${parsedMaxTokens.value.toLocaleString()}`
                    : ''
                setTestFeedback({
                    slot,
                    error: false,
                    text: `${slot === 'primary' ? '주 모델' : '예비 모델'} (${modelId}${tokenNote}) · 텍스트 응답 정상 확인`,
                })
            } catch (error) {
                if (signal.aborted) return
                logClientEvent(
                    'role_model_test_failed',
                    {
                        area: 'settings',
                        action: slot,
                        roleId: role.role_id,
                        provider: model.provider,
                        modelId,
                        elapsedMs: Math.round(performance.now() - startedAt),
                        errorCode: classifyClientError(error),
                    },
                    'warn',
                )
                setTestFeedback({
                    slot,
                    error: true,
                    text: getErrorMessage(error, '모델 응답 확인 실패'),
                })
            } finally {
                if (probe.current === lifetime) probe.current = null
                if (!signal.aborted) setTestingSlot(null)
            }
        }, lifetime.signal)
    }

    /** 검증을 통과한 모델 쌍 저장 및 기존 역할 스냅샷 반영 */
    async function save() {
        if (!models || disabled) return
        await runRequest(async (signal) => {
            setSaving(true)
            setFeedback(null)
            try {
                await saveRoleModels(role.role_id, models, signal)
                if (signal.aborted) return
                setPrimary(models.primary)
                setFallback(models.fallback)
                setPrimaryMaxTokensInput(formatMaxTokensDraft(models.primary.max_tokens))
                setFallbackMaxTokensInput(formatMaxTokensDraft(models.fallback?.max_tokens))
                logClientEvent('role_models_saved', {
                    area: 'settings',
                    roleId: role.role_id,
                    provider: models.primary.provider,
                    modelId: models.primary.model_id,
                    status: 'saved',
                })
                onSaved(models)
                setFeedback({ error: false, text: `${role.label} 모델 설정을 저장했습니다. 다음 작업부터 적용됩니다.` })
            } catch (error) {
                if (signal.aborted) return
                logClientEvent(
                    'role_models_save_failed',
                    {
                        area: 'settings',
                        roleId: role.role_id,
                        provider: models.primary.provider,
                        modelId: models.primary.model_id,
                        errorCode: classifyClientError(error),
                    },
                    'warn',
                )
                setFeedback({ error: true, text: getErrorMessage(error, '모델 설정 저장 실패') })
            } finally {
                if (!signal.aborted) setSaving(false)
            }
        })
    }

    return {
        primary, changePrimary, fallback, changeFallback,
        primaryMaxTokensInput, setPrimaryMaxTokensInput, fallbackMaxTokensInput, setFallbackMaxTokensInput,
        primaryId, fallbackId, primaryMaxTokens, fallbackMaxTokens, duplicate, canSave: models !== null,
        saving, testingSlot, feedback, testFeedback, save, test,
    }
}
