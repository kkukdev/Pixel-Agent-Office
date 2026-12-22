import { useCallback, useEffect, useRef, useState } from 'react'

import { getErrorMessage } from '../../../shared/api/apiClient'
import { readModelSettings, readProviderCatalog } from './modelSettingsApi'
import type { ModelSettingsSnapshot, ProviderSettings } from './modelSettingsValidation'


/** 공급자 하나를 제외한 카탈로그 로딩 집합 반환 */
function withoutProvider(current: ReadonlySet<string>, provider: string): ReadonlySet<string> {
    if (!current.has(provider)) return current
    const next = new Set(current)
    next.delete(provider)
    return next
}


/** 모델 설정 스냅샷, 선택 역할 및 공급자별 카탈로그 조회 상태 관리 */
export function useModelSettings() {
    const [settings, setSettings] = useState<ModelSettingsSnapshot | null>(null)
    const [roleId, setRoleId] = useState('')
    const [loadError, setLoadError] = useState('')
    const [catalogs, setCatalogs] = useState<Record<string, string[]>>({})
    const [catalogFeedback, setCatalogFeedback] = useState<{ error: boolean; text: string } | null>(null)
    const [loadingCatalogs, setLoadingCatalogs] = useState<ReadonlySet<string>>(() => new Set())
    const catalogControllers = useRef<Map<string, AbortController>>(new Map())

    /** 공급자별 최신 요청의 로딩·목록·피드백만 반영 */
    const fetchProviderCatalog = useCallback(async (
        provider: Pick<ProviderSettings, 'provider_id' | 'label'>,
        options: { silent?: boolean } = {},
    ) => {
        const { silent = false } = options
        catalogControllers.current.get(provider.provider_id)?.abort()
        const controller = new AbortController()
        catalogControllers.current.set(provider.provider_id, controller)

        setLoadingCatalogs((current) => new Set([...current, provider.provider_id]))
        if (!silent) setCatalogFeedback(null)

        try {
            const ids = await readProviderCatalog(provider.provider_id, controller.signal)
            if (controller.signal.aborted) return

            setCatalogs((current) => ({ ...current, [provider.provider_id]: ids }))
            if (!silent) {
                setCatalogFeedback({
                    error: false,
                    text: ids.length
                        ? `${provider.label} 모델 후보 ${ids.length}개를 불러왔습니다. 아래 드롭다운에서 선택하거나 목록에 없는 모델 ID를 직접 입력할 수 있습니다.`
                        : `${provider.label}에서 조회된 모델이 없습니다. 모델 ID를 직접 입력해 주세요.`,
                })
            }
        } catch (error) {
            if (!controller.signal.aborted && !silent) {
                setCatalogFeedback({
                    error: true,
                    text: getErrorMessage(error, '모델 목록 조회 실패'),
                })
            }
        } finally {
            // 교체·취소된 요청의 종료가 최신 요청의 로딩 표시를 지우지 않도록 소유권 확인
            if (catalogControllers.current.get(provider.provider_id) === controller) {
                catalogControllers.current.delete(provider.provider_id)
                setLoadingCatalogs((current) => withoutProvider(current, provider.provider_id))
            }
        }
    }, [])

    useEffect(() => {
        const controller = new AbortController()
        const activeCatalogControllers = catalogControllers.current

        /** 초기 설정 조회 및 등록된 공급자의 카탈로그 조회 시작 */
        async function load() {
            try {
                const data = await readModelSettings(controller.signal)
                if (controller.signal.aborted) return
                setSettings(data)
                setRoleId(data.roles[0]?.role_id ?? '')

                // API 키가 이미 등록된 공급자는 초기 진입 시 배너 없이 후보 카탈로그 백그라운드 조회
                for (const provider of data.providers) {
                    if (provider.key_configured) {
                        void fetchProviderCatalog(provider, { silent: true })
                    }
                }
            } catch (error) {
                if (!controller.signal.aborted) {
                    setLoadError(getErrorMessage(error, '모델 설정 조회 실패'))
                }
            }
        }
        void load()
        return () => {
            controller.abort()
            for (const catalogController of activeCatalogControllers.values()) {
                catalogController.abort()
            }
            activeCatalogControllers.clear()
        }
    }, [fetchProviderCatalog])

    /** 저장된 키 상태 반영과 기존 키로 시작한 카탈로그 응답 무효화 */
    function updateKeyStatus(provider: ProviderSettings, configured: boolean) {
        const previous = catalogControllers.current.get(provider.provider_id)
        catalogControllers.current.delete(provider.provider_id)
        previous?.abort()
        setLoadingCatalogs((current) => withoutProvider(current, provider.provider_id))
        setSettings((current) => current && ({
            ...current,
            providers: current.providers.map((entry) => entry.provider_id === provider.provider_id
                ? { ...entry, key_configured: configured }
                : entry),
        }))
        setCatalogs((current) => ({ ...current, [provider.provider_id]: [] }))
        setCatalogFeedback(null)
        if (configured) {
            void fetchProviderCatalog(provider, { silent: true })
        }
    }

    return {
        settings,
        setSettings,
        roleId,
        setRoleId,
        loadError,
        catalogs,
        catalogFeedback,
        loadingCatalogs,
        fetchProviderCatalog,
        updateKeyStatus,
    }
}
