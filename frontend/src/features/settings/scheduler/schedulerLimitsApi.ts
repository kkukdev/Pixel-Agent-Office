/** 전역·모델별 또는 역할별 실행 한도 저장 요청 */

import { requestVoid } from '../../../shared/api/apiClient'
import { MODEL_SETTINGS_PATH } from '../model/modelSettingsValidation'
import type { SchedulerLimits } from './schedulerLimitsValidation'


/** 전역 한도와 공급자별 모델 한도 전체를 한 번에 저장 */
export function saveSchedulerLimits(limits: SchedulerLimits, signal: AbortSignal): Promise<void> {
    return requestVoid(`${MODEL_SETTINGS_PATH}/scheduler`, {
        method: 'PUT',
        action: 'scheduler-settings-update',
        jsonBody: {
            max_concurrent_tasks: limits.maxConcurrentTasks,
            provider_model_max_parallel_runs: limits.providerModelLimits,
        },
        fallbackMessage: '동시 실행 한도를 저장하지 못했습니다.',
        signal,
    })
}

/** 지정 역할의 좌석 범위 내 동시 실행 한도 저장 */
export function saveRoleParallelLimit(roleId: string, limit: number, signal: AbortSignal): Promise<void> {
    return requestVoid(`${MODEL_SETTINGS_PATH}/roles/${encodeURIComponent(roleId)}/parallel-limit`, {
        method: 'PUT',
        action: 'role-parallel-limit-update',
        jsonBody: { max_parallel_runs: limit },
        fallbackMessage: '역할 동시 실행 한도를 저장하지 못했습니다.',
        signal,
    })
}
