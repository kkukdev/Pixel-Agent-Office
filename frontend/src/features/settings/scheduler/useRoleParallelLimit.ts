import { useState } from 'react'

import { getErrorMessage } from '../../../shared/api/apiClient'
import { classifyClientError, logClientEvent } from '../../../shared/log/clientLog'
import type { RoleSettings } from '../model/modelSettingsValidation'
import type { RunModelSettingsRequest } from '../model/useModelSettingsRequest'
import { saveRoleParallelLimit } from './schedulerLimitsApi'
import { parseIntegerInput } from './schedulerLimitsValidation'


/** 역할별 실행 한도 선택·좌석 범위 검증 및 저장 피드백 관리 */
export function useRoleParallelLimit(
    role: RoleSettings,
    disabled: boolean,
    runRequest: RunModelSettingsRequest,
    onSaved: (maxParallelRuns: number) => void,
) {
    const [draftLimit, setDraftLimit] = useState<number | null>(null)
    const [pending, setPending] = useState(false)
    const [feedback, setFeedback] = useState<{ error: boolean; text: string } | null>(null)

    const selectedLimit = draftLimit ?? role.max_parallel_runs
    const seatPresets = Array.from({ length: role.seat_count + 1 }, (_, index) => index)
    const isDirty = selectedLimit !== role.max_parallel_runs
    const parsedLimit = parseIntegerInput(String(selectedLimit), 0, role.seat_count)

    /** 역할 한도 선택값 변경 및 이전 피드백 초기화 */
    function selectLimit(value: number) {
        setDraftLimit(value)
        setFeedback(null)
    }

    /** 0부터 배정 좌석 수까지 허용하고 대상 역할의 스냅샷에 반영 */
    async function saveRoleLimit() {
        if (disabled || !parsedLimit.valid) return
        const limit = parsedLimit.value
        await runRequest(async (signal) => {
            setPending(true)
            setFeedback(null)
            try {
                await saveRoleParallelLimit(role.role_id, limit, signal)
                if (signal.aborted) return
                logClientEvent('role_parallel_limit_saved', {
                    area: 'settings',
                    roleId: role.role_id,
                    status: limit,
                })
                onSaved(limit)
                setFeedback({
                    error: false,
                    text: `${role.label} 역할의 동시 실행 한도를 ${limit}건으로 저장했습니다.`,
                })
            } catch (error) {
                if (signal.aborted) return
                logClientEvent('role_parallel_limit_save_failed', {
                    area: 'settings',
                    roleId: role.role_id,
                    errorCode: classifyClientError(error),
                }, 'warn')
                setFeedback({ error: true, text: getErrorMessage(error, '역할 동시 실행 한도 저장 실패') })
            } finally {
                if (!signal.aborted) setPending(false)
            }
        })
    }

    return {
        selectedLimit, selectLimit, pending, feedback, seatPresets, isDirty,
        canSave: parsedLimit.valid, saveRoleLimit,
    }
}
