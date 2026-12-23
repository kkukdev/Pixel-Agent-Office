import { useState } from 'react'

import { getErrorMessage } from '../../../shared/api/apiClient'
import { classifyClientError, logClientEvent } from '../../../shared/log/clientLog'
import { updateProviderKey, type ProviderKeyMethod } from './modelSettingsApi'
import type { RunModelSettingsRequest } from './useModelSettingsRequest'


/** 공급자 키 입력과 저장·삭제 상태 및 피드백 관리 */
export function useProviderKey(
    providerId: string,
    disabled: boolean,
    runRequest: RunModelSettingsRequest,
    onSaved: (configured: boolean) => void,
    onSettled: () => void,
) {
    const [apiKey, setApiKey] = useState('')
    const [pending, setPending] = useState<ProviderKeyMethod | null>(null)
    const [feedback, setFeedback] = useState<{ error: boolean; text: string } | null>(null)

    /** 키 입력을 정리한 뒤 허용된 한 건의 저장·삭제 실행 및 결과 표시 */
    async function changeKey(method: ProviderKeyMethod) {
        const key = apiKey.trim()
        if (disabled || pending || (method === 'PUT' && !key)) return

        await runRequest(async (signal) => {
            setPending(method)
            setFeedback(null)
            setApiKey('')
            try {
                await updateProviderKey(providerId, method, key, signal)
                if (signal.aborted) return
                logClientEvent(
                    method === 'PUT' ? 'provider_key_saved' : 'provider_key_deleted',
                    {
                        area: 'settings',
                        provider: providerId,
                        status: method === 'PUT' ? 'saved' : 'deleted',
                    },
                )
                onSaved(method === 'PUT')
                setFeedback({
                    error: false,
                    text: method === 'PUT'
                        ? '키를 검증하고 저장했습니다. 새 요청부터 적용됩니다.'
                        : 'API 키를 삭제했습니다.',
                })
            } catch (error) {
                if (signal.aborted) return
                logClientEvent(
                    'provider_key_change_failed',
                    {
                        area: 'settings',
                        action: method === 'PUT' ? 'provider-key-update' : 'provider-key-delete',
                        provider: providerId,
                        errorCode: classifyClientError(error),
                    },
                    'warn',
                )
                setFeedback({ error: true, text: getErrorMessage(error, 'API 키 변경 실패') })
            } finally {
                if (!signal.aborted) {
                    setPending(null)
                    onSettled()
                }
            }
        })
    }

    return { apiKey, setApiKey, pending, feedback, changeKey }
}
