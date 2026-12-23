/** 모델 설정 조회, 공급자 키 관리 및 역할 모델 요청 */

import { requestJson, requestVoid } from '../../../shared/api/apiClient'
import {
    MODEL_SETTINGS_PATH,
    type ModelSettingsSnapshot,
    type RoleModelPair,
} from './modelSettingsValidation'


export type ProviderKeyMethod = 'PUT' | 'DELETE'


/** 전체 모델 설정 스냅샷 조회 */
export function readModelSettings(signal: AbortSignal): Promise<ModelSettingsSnapshot> {
    return requestJson<ModelSettingsSnapshot>(MODEL_SETTINGS_PATH, {
        signal,
        fallbackMessage: '모델 설정을 불러오지 못했습니다.',
    })
}

/** 지정 공급자가 반환한 모델 ID 목록 조회 */
export function readProviderCatalog(provider: string, signal: AbortSignal): Promise<string[]> {
    return requestJson<string[]>(`${MODEL_SETTINGS_PATH}/${encodeURIComponent(provider)}/models`, {
        signal,
        fallbackMessage: '모델 목록을 불러오지 못했습니다.',
    })
}

/** 공급자 API 키 검증·저장 또는 삭제 요청. 삭제 시 본문 생략 */
export function updateProviderKey(
    provider: string,
    method: ProviderKeyMethod,
    apiKey: string,
    signal: AbortSignal,
): Promise<void> {
    return requestVoid(`${MODEL_SETTINGS_PATH}/providers/${encodeURIComponent(provider)}/key`, {
        method,
        action: method === 'PUT' ? 'provider-key-update' : 'provider-key-delete',
        ...(method === 'PUT' ? { jsonBody: { api_key: apiKey } } : {}),
        fallbackMessage: 'API 키를 변경하지 못했습니다.',
        signal,
    })
}

/** 지정 모델의 텍스트 응답 확인. 토큰 수 기본값 사용 시 필드 생략 */
export function testProviderModel(
    provider: string,
    modelId: string,
    maxTokens: number | null,
    signal: AbortSignal,
): Promise<void> {
    return requestVoid(`${MODEL_SETTINGS_PATH}/${encodeURIComponent(provider)}/test`, {
        method: 'POST',
        action: `${provider}-model-test`,
        jsonBody: maxTokens === null ? { model_id: modelId } : { model_id: modelId, max_tokens: maxTokens },
        fallbackMessage: '모델 ID를 확인해 주세요.',
        signal,
    })
}

/** 대상 역할의 정규화된 주·예비 모델 저장 */
export function saveRoleModels(roleId: string, models: RoleModelPair, signal: AbortSignal): Promise<void> {
    return requestVoid(`${MODEL_SETTINGS_PATH}/roles/${encodeURIComponent(roleId)}`, {
        method: 'PUT',
        action: 'role-models-update',
        jsonBody: models,
        fallbackMessage: '모델 ID를 확인해 주세요.',
        signal,
    })
}
