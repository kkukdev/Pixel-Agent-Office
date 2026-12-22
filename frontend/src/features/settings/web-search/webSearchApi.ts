/** 웹 검색 설정 조회, 공급자 키 관리·테스트 검색 및 정책 저장 요청 */

import { requestJson, requestVoid } from '../../../shared/api/apiClient'
import {
    SEARCH_SETTINGS_PATH,
    type SearchPolicyPayload,
    type SearchProviderId,
    type SearchSettingsSnapshot,
    type SearchTestResult,
} from './webSearchValidation'


export type SearchProviderKeyMethod = 'PUT' | 'DELETE'


/** 웹 검색 설정 전체 스냅샷 조회 */
export function readSearchSettings(
    signal: AbortSignal,
    fallbackMessage = '웹 검색 설정을 불러오지 못했습니다.',
): Promise<SearchSettingsSnapshot> {
    return requestJson<SearchSettingsSnapshot>(SEARCH_SETTINGS_PATH, {
        signal,
        fallbackMessage,
    })
}

/** 웹 검색 공급자 API 키 검증·저장 또는 삭제 요청. 삭제 시 본문 생략 */
export function updateSearchProviderKey(
    providerId: SearchProviderId,
    method: SearchProviderKeyMethod,
    apiKey: string,
    signal: AbortSignal,
): Promise<void> {
    return requestVoid(`${SEARCH_SETTINGS_PATH}/providers/${encodeURIComponent(providerId)}/key`, {
        method,
        action: method === 'PUT' ? 'search-provider-key-update' : 'search-provider-key-delete',
        ...(method === 'PUT' ? { jsonBody: { api_key: apiKey } } : {}),
        fallbackMessage: '웹 검색 API 키를 변경하지 못했습니다.',
        signal,
    })
}

/** 등록된 웹 검색 공급자 키로 실제 테스트 검색 실행 */
export function testSearchProvider(
    providerId: SearchProviderId,
    signal: AbortSignal,
): Promise<SearchTestResult> {
    return requestJson<SearchTestResult>(`${SEARCH_SETTINGS_PATH}/providers/${encodeURIComponent(providerId)}/test`, {
        method: 'POST',
        action: 'search-provider-test',
        jsonBody: {},
        fallbackMessage: '테스트 검색을 완료하지 못했습니다.',
        signal,
    })
}

/** 웹 검색 우선순위, 본문 추출·다회전 예산 및 역할별 기본 모드 저장 */
export function saveSearchPolicy(
    payload: SearchPolicyPayload,
    signal: AbortSignal,
): Promise<void> {
    return requestVoid(`${SEARCH_SETTINGS_PATH}/policy`, {
        method: 'PUT',
        action: 'search-policy-update',
        jsonBody: payload,
        fallbackMessage: '웹 검색 정책을 저장하지 못했습니다.',
        signal,
    })
}
