import { useEffect, useState } from 'react'

import { requestJson } from '../../shared/api/apiClient'


export type WebSearchMode = 'auto' | 'on' | 'off'

export const WEB_SEARCH_MODE_LABELS: Record<WebSearchMode, string> = {
    auto: '자동 판단',
    on: '항상 사용',
    off: '사용 안 함',
}

const DEFAULT_ROLE_SEARCH_MODES: Record<string, WebSearchMode> = {
    researcher: 'on',
    developer: 'auto',
    planner: 'auto',
    qa: 'auto',
    editor: 'auto',
    pm: 'off',
}

interface SearchSettingsDefaultsResponse {
    providers?: Array<{ key_configured?: boolean }>
    roles?: Array<{ role_id?: string; default_mode?: string }>
}

export interface WebSearchDefaultsState {
    roleDefaults: Record<string, WebSearchMode>
    hasConfiguredProvider: boolean | null
    defaultForRole: (roleId: string | null | undefined) => WebSearchMode
}


/**
 * 웹 검색 모드 값(`auto`/`on`/`off`/`null`)을 사용자 표시 라벨로 변환
 *
 * @param mode 작업 또는 예약에 저장된 웹 검색 모드
 * @returns 한국어 표시 라벨
 */
export function formatWebSearchModeLabel(mode: WebSearchMode | null | undefined): string {
    if (!mode) return '역할 기본값'
    return WEB_SEARCH_MODE_LABELS[mode]
}


/**
 * 서버에 저장된 역할별 기본 웹 검색 정책과 검색 API 키 등록 여부를 조회하는 훅
 *
 * @returns 역할별 기본 모드 조회 함수와 공급자 키 등록 여부
 */
export function useWebSearchDefaults(): WebSearchDefaultsState {
    const [roleDefaults, setRoleDefaults] = useState<Record<string, WebSearchMode>>(DEFAULT_ROLE_SEARCH_MODES)
    const [hasConfiguredProvider, setHasConfiguredProvider] = useState<boolean | null>(null)

    useEffect(() => {
        const controller = new AbortController()

        async function loadDefaults() {
            try {
                const payload = await requestJson<SearchSettingsDefaultsResponse>('/api/search-settings', {
                    signal: controller.signal,
                    fallbackMessage: '웹 검색 기본 설정을 불러오지 못했습니다.',
                })
                if (controller.signal.aborted || !payload) return

                const nextDefaults: Record<string, WebSearchMode> = { ...DEFAULT_ROLE_SEARCH_MODES }
                if (Array.isArray(payload.roles)) {
                    for (const role of payload.roles) {
                        if (
                            typeof role.role_id === 'string'
                            && (role.default_mode === 'auto' || role.default_mode === 'on' || role.default_mode === 'off')
                        ) {
                            nextDefaults[role.role_id] = role.default_mode
                        }
                    }
                }
                setRoleDefaults(nextDefaults)
                if (Array.isArray(payload.providers)) {
                    setHasConfiguredProvider(payload.providers.some((provider) => provider.key_configured === true))
                }
            } catch {
                // 설정 조회 실패 시 내장 역할 기본값을 유지
            }
        }

        void loadDefaults()
        return () => controller.abort()
    }, [])

    return {
        roleDefaults,
        hasConfiguredProvider,
        defaultForRole(roleId: string | null | undefined): WebSearchMode {
            if (!roleId) return 'auto'
            return roleDefaults[roleId] ?? DEFAULT_ROLE_SEARCH_MODES[roleId] ?? 'auto'
        },
    }
}
