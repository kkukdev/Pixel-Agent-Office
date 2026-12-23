import { useEffect, useState } from 'react'

import { getErrorMessage } from '../../../shared/api/apiClient'
import { classifyClientError, logClientEvent } from '../../../shared/log/clientLog'
import { useModelSettingsRequest } from '../model/useModelSettingsRequest'
import { readSearchSettings, saveSearchPolicy } from './webSearchApi'
import {
    applyPolicyToSnapshot,
    createSearchPolicyDraft,
    DEFAULT_SEARCH_POLICY_DRAFT,
    validateSearchPolicyDraft,
    type SearchPolicyDraft,
    type SearchProviderId,
    type SearchSettingsSnapshot,
    type WebSearchMode,
} from './webSearchValidation'


/** 웹 검색 설정 조회, 정책 초안 편집·검증 및 저장 요청 상태 관리 */
export function useWebSearchSettings() {
    const [snapshot, setSnapshot] = useState<SearchSettingsSnapshot | null>(null)
    const [loadError, setLoadError] = useState('')
    const [draft, setDraft] = useState<SearchPolicyDraft>(DEFAULT_SEARCH_POLICY_DRAFT)
    const [savingPolicy, setSavingPolicy] = useState(false)
    const [policyFeedback, setPolicyFeedback] = useState<{ error: boolean; text: string } | null>(null)
    const request = useModelSettingsRequest()

    useEffect(() => {
        const controller = new AbortController()

        /** 초기 웹 검색 설정 조회 및 정책 초안 동기화 */
        async function load() {
            try {
                const data = await readSearchSettings(controller.signal)
                if (controller.signal.aborted) return
                setSnapshot(data)
                setDraft(createSearchPolicyDraft(data))
            } catch (error) {
                if (!controller.signal.aborted) {
                    setLoadError(getErrorMessage(error, '웹 검색 설정 조회 실패'))
                }
            }
        }

        void load()
        return () => controller.abort()
    }, [])

    const validation = validateSearchPolicyDraft(draft)

    /** 지정 공급자의 키 등록 상태 스냅샷 반영 */
    function handleProviderKeySaved(providerId: SearchProviderId, configured: boolean) {
        setSnapshot((current) => current && ({
            ...current,
            providers: current.providers.map((entry) => entry.provider_id === providerId
                ? { ...entry, key_configured: configured }
                : entry),
        }))
    }

    /** 정책 초안의 일부 필드 갱신 및 이전 저장 피드백 초기화 */
    function updatePolicy(patch: Partial<SearchPolicyDraft>) {
        setDraft((current) => ({ ...current, ...patch }))
        setPolicyFeedback(null)
    }

    /** URL당 최대 길이 변경 시 전체 본문 총량 예산 하한 보정 */
    function setExtractCharsPerUrl(value: number) {
        setDraft((current) => ({
            ...current,
            extractMaxCharsPerUrl: value,
            extractTotalMaxChars: current.extractTotalMaxChars < value ? value : current.extractTotalMaxChars,
        }))
        setPolicyFeedback(null)
    }

    /** 최대 재검색 회전 수 변경 시 총 쿼리 상한 하한 보정 */
    function setMaxRounds(value: number) {
        setDraft((current) => ({
            ...current,
            maxRounds: value,
            maxTotalQueries: current.maxTotalQueries < value ? value : current.maxTotalQueries,
        }))
        setPolicyFeedback(null)
    }

    /** 지정 역할의 기본 웹 검색 모드 갱신 */
    function setRoleDefault(roleId: string, mode: WebSearchMode) {
        setDraft((current) => ({
            ...current,
            roleDefaults: { ...current.roleDefaults, [roleId]: mode },
        }))
        setPolicyFeedback(null)
    }

    /** 검증된 웹 검색 정책 저장 및 스냅샷·피드백 갱신 */
    async function savePolicy() {
        if (!snapshot || request.pending) return
        if (!validation.valid) {
            const message = validation.errors.basic
                ?? validation.errors.extract
                ?? validation.errors.multiRound
                ?? validation.errors.roles
                ?? '웹 검색 정책 입력값을 확인해 주세요.'
            setPolicyFeedback({ error: true, text: message })
            return
        }

        const payload = validation.payload
        await request.run(async (signal) => {
            setSavingPolicy(true)
            setPolicyFeedback(null)
            try {
                await saveSearchPolicy(payload, signal)
                if (signal.aborted) return
                setSnapshot((current) => current && applyPolicyToSnapshot(current, payload))
                logClientEvent('search_policy_saved', {
                    area: 'settings',
                    provider: draft.primaryProvider,
                    status: 'saved',
                })
                setPolicyFeedback({
                    error: false,
                    text: '웹 검색 우선순위와 역할별 기본 정책을 저장했습니다.',
                })
            } catch (error) {
                if (signal.aborted) return
                logClientEvent(
                    'search_policy_save_failed',
                    {
                        area: 'settings',
                        errorCode: classifyClientError(error),
                    },
                    'warn',
                )
                setPolicyFeedback({ error: true, text: getErrorMessage(error, '웹 검색 정책 저장 실패') })
            } finally {
                if (!signal.aborted) setSavingPolicy(false)
            }
        })
    }

    return {
        snapshot,
        loadError,
        draft,
        validation,
        busy: request.pending,
        runRequest: request.run,
        savingPolicy,
        policyFeedback,
        handleProviderKeySaved,
        updatePolicy,
        setExtractCharsPerUrl,
        setMaxRounds,
        setRoleDefault,
        savePolicy,
    }
}
