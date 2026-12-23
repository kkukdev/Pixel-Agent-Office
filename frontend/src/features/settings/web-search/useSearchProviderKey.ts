import { useState } from 'react'

import { getErrorMessage } from '../../../shared/api/apiClient'
import { classifyClientError, logClientEvent } from '../../../shared/log/clientLog'
import type { RunModelSettingsRequest } from '../model/useModelSettingsRequest'
import {
    testSearchProvider,
    updateSearchProviderKey,
    type SearchProviderKeyMethod,
} from './webSearchApi'
import type { SearchProviderInfo, SearchTestResult } from './webSearchValidation'


/** 개별 웹 검색 공급자 키 입력·삭제 확인, 테스트 검색 및 피드백 상태 관리 */
export function useSearchProviderKey(
    provider: SearchProviderInfo,
    disabled: boolean,
    runRequest: RunModelSettingsRequest,
    onSaved: (configured: boolean) => void,
) {
    const [apiKey, setApiKey] = useState('')
    const [pending, setPending] = useState<'PUT' | 'DELETE' | 'TEST' | null>(null)
    const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false)
    const [feedback, setFeedback] = useState<{ error: boolean; text: string } | null>(null)
    const [testResult, setTestResult] = useState<SearchTestResult | null>(null)

    /** 키 등록·교체 또는 삭제 요청 실행 후 키 상태 및 피드백 갱신 */
    async function changeKey(method: SearchProviderKeyMethod) {
        const key = apiKey.trim()
        if (disabled || pending || (method === 'PUT' && !key)) return

        await runRequest(async (signal) => {
            setPending(method)
            setFeedback(null)
            setTestResult(null)
            setApiKey('')
            try {
                await updateSearchProviderKey(provider.provider_id, method, key, signal)
                if (signal.aborted) return
                setConfirmDeleteOpen(false)
                logClientEvent(
                    method === 'PUT' ? 'search_provider_key_saved' : 'search_provider_key_deleted',
                    {
                        area: 'settings',
                        provider: provider.provider_id,
                        status: method === 'PUT' ? 'saved' : 'deleted',
                    },
                )
                onSaved(method === 'PUT')
                setFeedback({
                    error: false,
                    text: method === 'PUT'
                        ? '웹 검색 API 키를 검증하고 저장했습니다.'
                        : '웹 검색 API 키를 삭제했습니다.',
                })
            } catch (error) {
                if (signal.aborted) return
                setConfirmDeleteOpen(false)
                logClientEvent(
                    'search_provider_key_change_failed',
                    {
                        area: 'settings',
                        action: method === 'PUT' ? 'search-provider-key-update' : 'search-provider-key-delete',
                        provider: provider.provider_id,
                        errorCode: classifyClientError(error),
                    },
                    'warn',
                )
                setFeedback({ error: true, text: getErrorMessage(error, '웹 검색 API 키 변경 실패') })
            } finally {
                if (!signal.aborted) setPending(null)
            }
        })
    }

    /** 등록된 키로 공급자 테스트 검색 실행 및 샘플 결과 표시 */
    async function runTestSearch() {
        if (disabled || pending || !provider.key_configured) return

        await runRequest(async (signal) => {
            setPending('TEST')
            setFeedback(null)
            setTestResult(null)
            try {
                const result = await testSearchProvider(provider.provider_id, signal)
                if (signal.aborted) return
                logClientEvent('search_provider_tested', {
                    area: 'settings',
                    provider: provider.provider_id,
                    status: 'ok',
                    elapsedMs: result.elapsed_ms,
                })
                setTestResult(result)
                setFeedback({
                    error: false,
                    text: `${provider.label} 테스트 검색 성공 (${result.result_count}건 · ${result.elapsed_ms}ms)`,
                })
            } catch (error) {
                if (signal.aborted) return
                logClientEvent(
                    'search_provider_test_failed',
                    {
                        area: 'settings',
                        provider: provider.provider_id,
                        errorCode: classifyClientError(error),
                    },
                    'warn',
                )
                setFeedback({ error: true, text: getErrorMessage(error, '테스트 검색 실패') })
            } finally {
                if (!signal.aborted) setPending(null)
            }
        })
    }

    return {
        apiKey, setApiKey, pending, confirmDeleteOpen, setConfirmDeleteOpen,
        feedback, testResult, changeKey, runTestSearch,
    }
}
