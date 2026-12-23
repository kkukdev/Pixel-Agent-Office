import { useRef, useState } from 'react'

import { getErrorMessage } from '../../../shared/api/apiClient'
import { classifyClientError, logClientEvent } from '../../../shared/log/clientLog'
import { normalizedModelId, type ModelSettingsSnapshot } from '../model/modelSettingsValidation'
import type { RunModelSettingsRequest } from '../model/useModelSettingsRequest'
import { saveSchedulerLimits } from './schedulerLimitsApi'
import { inspectSchedulerLimits, type ModelLimitDraftRow, type SchedulerLimits } from './schedulerLimitsValidation'


/** 저장된 설정에서 편집 행 생성. 공급자 및 모델 표시 순서 유지 */
function createModelLimitRows(settings: ModelSettingsSnapshot): ModelLimitDraftRow[] {
    const rows: ModelLimitDraftRow[] = []
    for (const provider of settings.providers) {
        for (const [modelId, limit] of Object.entries(provider.model_max_parallel_runs)) {
            rows.push({
                key: `initial-${rows.length + 1}`,
                provider: provider.provider_id,
                modelId,
                limitInput: String(limit),
            })
        }
    }
    return rows
}

/** 공급자 카탈로그와 역할에 배정된 모델을 병합해 자동완성 후보 구성 */
function getSuggestedModels(settings: ModelSettingsSnapshot, catalogs: Record<string, string[]>) {
    const suggestedModelsByProvider: Record<string, string[]> = {}
    for (const provider of settings.providers) {
        const suggestions = new Set<string>(catalogs[provider.provider_id] ?? [])
        for (const role of settings.roles) {
            if (role.models.primary.provider === provider.provider_id && role.models.primary.model_id) {
                suggestions.add(normalizedModelId(role.models.primary))
            }
            if (role.models.fallback?.provider === provider.provider_id && role.models.fallback.model_id) {
                suggestions.add(normalizedModelId(role.models.fallback))
            }
        }
        suggestedModelsByProvider[provider.provider_id] = Array.from(suggestions)
    }
    return suggestedModelsByProvider
}

/** 전역·모델별 한도 편집 초안, 검증 결과 및 저장 피드백 관리 */
export function useSchedulerLimits(
    settings: ModelSettingsSnapshot,
    catalogs: Record<string, string[]>,
    disabled: boolean,
    runRequest: RunModelSettingsRequest,
    onSaved: (limits: SchedulerLimits) => void,
) {
    const nextRowKey = useRef(0)
    const [maxConcurrentDraft, setMaxConcurrentDraft] = useState<string | null>(null)
    const [rowsDraft, setRowsDraft] = useState<ModelLimitDraftRow[] | null>(null)
    const [pending, setPending] = useState(false)
    const [feedback, setFeedback] = useState<{ error: boolean; text: string } | null>(null)

    // 저장 중 탭을 다시 연 폼은 편집을 시작하기 전까지 갱신된 서버 설정 표시
    const maxConcurrentInput = maxConcurrentDraft ?? String(settings.max_concurrent_tasks)
    const rows = rowsDraft ?? createModelLimitRows(settings)
    const { parsedGlobal, rowsWithErrors, submission } = inspectSchedulerLimits(maxConcurrentInput, rows)
    const totalSeatCount = settings.roles.reduce((sum, role) => sum + role.seat_count, 0)
    const globalPresets = Array.from(new Set([1, 2, 4, 6, totalSeatCount].filter((value) => value >= 1)))
        .sort((a, b) => a - b)
    const suggestedModelsByProvider = getSuggestedModels(settings, catalogs)

    /** 전역 한도 입력과 이전 저장 피드백 갱신 */
    function updateGlobalLimit(value: string) {
        setMaxConcurrentDraft(value)
        setFeedback(null)
    }

    /** 기본 공급자와 한도 1로 새 편집 행 추가 */
    function addModelLimitRow() {
        nextRowKey.current += 1
        const key = `row-${nextRowKey.current}`
        const provider = settings.providers[0]?.provider_id ?? 'nvidia'
        setRowsDraft((current) => [...(current ?? rows), { key, provider, modelId: '', limitInput: '1' }])
        setFeedback(null)
    }

    /** 지정한 모델 한도 행의 입력값 반영 */
    function updateRow(key: string, patch: Partial<Omit<ModelLimitDraftRow, 'key'>>) {
        setRowsDraft((current) => (current ?? rows).map((row) => row.key === key ? { ...row, ...patch } : row))
        setFeedback(null)
    }

    /** 지정한 모델 한도 행 삭제 */
    function removeRow(key: string) {
        setRowsDraft((current) => (current ?? rows).filter((row) => row.key !== key))
        setFeedback(null)
    }

    /** 검증된 전체 한도를 저장하고 정규화된 입력값 및 상위 설정 갱신 */
    async function saveScheduler() {
        if (disabled || !submission) return
        const { limits, normalizedRows } = submission
        await runRequest(async (signal) => {
            setPending(true)
            setFeedback(null)
            try {
                await saveSchedulerLimits(limits, signal)
                if (signal.aborted) return
                setMaxConcurrentDraft(String(limits.maxConcurrentTasks))
                setRowsDraft(normalizedRows)
                logClientEvent('scheduler_limits_saved', {
                    area: 'settings',
                    status: limits.maxConcurrentTasks,
                })
                onSaved(limits)
                setFeedback({
                    error: false,
                    text: '전역 및 모델별 동시 실행 한도를 저장했습니다. 새 작업 점유부터 바로 적용됩니다.',
                })
            } catch (error) {
                if (signal.aborted) return
                logClientEvent('scheduler_limits_save_failed', {
                    area: 'settings',
                    errorCode: classifyClientError(error),
                }, 'warn')
                setFeedback({ error: true, text: getErrorMessage(error, '동시 실행 한도 저장 실패') })
            } finally {
                if (!signal.aborted) setPending(false)
            }
        })
    }

    return {
        maxConcurrentInput, updateGlobalLimit, rows, rowsWithErrors, pending, feedback,
        totalSeatCount, globalPresets, parsedGlobal, suggestedModelsByProvider,
        canSave: submission !== null, addModelLimitRow, updateRow, removeRow, saveScheduler,
    }
}
