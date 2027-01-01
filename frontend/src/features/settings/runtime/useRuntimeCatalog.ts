import { useCallback, useEffect, useState } from 'react'

import { getErrorMessage } from '../../../shared/api/apiClient'
import { readRuntimeCatalog, type RuntimeCatalog, type RuntimeProfileStatus } from './runtimeApi'

type CatalogResult = { catalog: RuntimeCatalog; error?: never } | { catalog?: never; error: string }

/** 역할 변경 또는 새로고침 시 이전 응답을 폐기하고 최신 런타임 선택지를 조회 */
export function useRuntimeCatalog(enabled: boolean, roleId?: string, autoRefresh = true) {
    const [revision, setRevision] = useState(0)
    const [response, setResponse] = useState<{ key: string; result: CatalogResult } | null>(null)
    const key = revision + ':' + (roleId ?? '')
    const refresh = useCallback(() => setRevision((value) => value + 1), [])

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
    const catalog = result?.catalog

    useEffect(() => {
        if (!enabled || !autoRefresh) return
        window.addEventListener('focus', refresh)
        const now = Date.now()
        const delays = catalog?.profiles.flatMap(({ quota_reset_at }) =>
            quota_reset_at !== null && quota_reset_at * 1000 > now ? [quota_reset_at * 1000 - now] : []) ?? []
        const delay = delays.length ? Math.min(...delays) : null
        // 브라우저 타이머 범위 안의 갱신 시각에 공급자 상태를 다시 조회하며 자동 승인 금지
        const timer = delay === null || delay > 2147483647 ? undefined
            : window.setTimeout(refresh, delay)
        return () => {
            window.removeEventListener('focus', refresh)
            window.clearTimeout(timer)
        }
    }, [enabled, autoRefresh, catalog, refresh])

    /** 저장한 프로필을 같은 카탈로그 조회의 현재 응답에만 반영 */
    function replaceProfile(profile: RuntimeProfileStatus) {
        setResponse((current) => {
            const catalog = current?.result.catalog
            if (!catalog || current?.key !== key) return current
            return {
                key,
                result: { catalog: {
                    ...catalog,
                    profiles: catalog.profiles.map((item) => item.profile_id === profile.profile_id ? profile : item),
                } },
            }
        })
    }

    return {
        catalog: result?.catalog,
        error: result?.error,
        loading: enabled && !result,
        refresh,
        replaceProfile,
    }
}
