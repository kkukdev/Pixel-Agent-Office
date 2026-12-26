import { useEffect, useState } from 'react'

import { getErrorMessage } from '../../../shared/api/apiClient'
import { readRuntimeCatalog, type RuntimeCatalog } from './runtimeApi'

type CatalogResult = { catalog: RuntimeCatalog; error?: never } | { catalog?: never; error: string }

/** 역할 변경 또는 새로고침 시 이전 응답을 폐기하고 최신 런타임 선택지를 조회 */
export function useRuntimeCatalog(enabled: boolean, roleId?: string) {
    const [revision, setRevision] = useState(0)
    const [response, setResponse] = useState<{ key: string; result: CatalogResult } | null>(null)
    const key = revision + ':' + (roleId ?? '')

    useEffect(() => {
        if (!enabled) return
        const controller = new AbortController()

        void readRuntimeCatalog(roleId, controller.signal).then((catalog) => {
            if (!controller.signal.aborted) setResponse({ key, result: { catalog } })
        }).catch((error: unknown) => {
            if (!controller.signal.aborted) {
                setResponse({ key, result: { error: getErrorMessage(error, '런타임 상태를 불러오지 못했습니다.') } })
            }
        })
        return () => controller.abort()
    }, [enabled, key, roleId])

    const result = enabled && response?.key === key ? response.result : null
    return {
        catalog: result?.catalog,
        error: result?.error,
        loading: enabled && !result,
        refresh: () => setRevision((value) => value + 1),
    }
}
