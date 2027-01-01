import { useCallback, useEffect, useState } from 'react'

import { ApiError, getErrorMessage } from '../../shared/api/apiClient'

type WorkspaceLoader<T> = (signal: AbortSignal) => Promise<T>
export type WorkspaceRead<T> =
    | { status: 'idle' | 'loading' }
    | { status: 'ready'; data: T }
    | { status: 'error'; message: string; retryable: boolean; code: number | null }

/** 선택이 바뀌면 이전 응답을 즉시 숨기고 요청을 취소하는 스냅샷 조회 훅 */
export function useWorkspaceRead<T>(load: WorkspaceLoader<T> | null) {
    const [revision, setRevision] = useState(0)
    const [response, setResponse] = useState<{ load: WorkspaceLoader<T>; revision: number; result: WorkspaceRead<T> } | null>(null)

    useEffect(() => {
        if (!load) return
        const controller = new AbortController()
        void load(controller.signal).then((data) => {
            if (!controller.signal.aborted) setResponse({ load, revision, result: { status: 'ready', data } })
        }).catch((error: unknown) => {
            if (controller.signal.aborted) return
            const code = error instanceof ApiError ? error.status : null
            setResponse({ load, revision, result: {
                status: 'error', code, retryable: code === null || code >= 500 || code === 409,
                message: getErrorMessage(error, '작업공간을 불러오지 못했습니다.'),
            } })
        })
        return () => controller.abort()
    }, [load, revision])

    const state: WorkspaceRead<T> = !load ? { status: 'idle' }
        : response?.load === load && response.revision === revision ? response.result : { status: 'loading' }
    const retry = useCallback(() => setRevision((value) => value + 1), [])
    return { state, retry }
}
