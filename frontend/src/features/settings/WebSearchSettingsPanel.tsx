import { useEffect, useId, useState } from 'react'

import { getErrorMessage, requestJson, requestVoid } from '../../shared/api/apiClient'
import { classifyClientError, logClientEvent } from '../../shared/log/clientLog'
import { AlertBanner, Badge, Button, ConfirmDialog, Panel } from '../../shared/ui'
import './WebSearchSettingsPanel.css'


export type SearchProviderId = 'tavily' | 'brave'
export type WebSearchMode = 'on' | 'auto' | 'off'

interface SearchProviderInfo {
    provider_id: SearchProviderId
    label: string
    key_configured: boolean
}

interface RoleSearchPolicy {
    role_id: string
    label: string
    default_mode: WebSearchMode
}

interface SearchSettingsSnapshot {
    providers: SearchProviderInfo[]
    provider_order: SearchProviderId[]
    max_results: number
    timeout_seconds: number
    extract_enabled: boolean
    extract_max_urls: number
    extract_max_chars_per_url: number
    extract_total_max_chars: number
    max_rounds: number
    max_total_queries: number
    max_pipeline_seconds: number
    roles: RoleSearchPolicy[]
}

interface SearchTestResult {
    provider_id: SearchProviderId
    result_count: number
    elapsed_ms: number
    sample_titles: string[]
}

const SEARCH_SETTINGS_PATH = '/api/search-settings'
const MAX_RESULTS_PRESETS = [3, 5, 8, 10] as const
const TIMEOUT_PRESETS = [5, 10, 15, 20] as const
const EXTRACT_MAX_URLS_PRESETS = [1, 2, 3, 5] as const
const EXTRACT_CHARS_PER_URL_PRESETS = [1500, 3000, 5000] as const
const EXTRACT_TOTAL_CHARS_PRESETS = [6000, 10000, 16000] as const
const MAX_ROUNDS_PRESETS = [1, 2, 3] as const
const MAX_TOTAL_QUERIES_PRESETS = [3, 6, 8, 10] as const
const MAX_PIPELINE_SECONDS_PRESETS = [60, 90, 120, 180] as const
const MODE_OPTIONS: readonly { value: WebSearchMode; label: string }[] = [
    { value: 'on', label: '항상' },
    { value: 'auto', label: '자동' },
    { value: 'off', label: '끄기' },
]


/**
 * 개별 웹 검색 공급자(Tavily·Brave) API 키 등록·삭제 및 테스트 검색 카드
 *
 * @param props 공급자 상태, 비활성 여부 및 저장 완료 콜백
 * @returns 웹 검색 공급자 카드 JSX 요소
 */
function SearchProviderKeyCard({
    provider,
    disabled,
    onSaving,
    onSaved,
}: {
    provider: SearchProviderInfo
    disabled: boolean
    onSaving: (saving: boolean) => void
    onSaved: (configured: boolean) => void
}) {
    const inputId = useId()
    const [apiKey, setApiKey] = useState('')
    const [pending, setPending] = useState<'PUT' | 'DELETE' | 'TEST' | null>(null)
    const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false)
    const [feedback, setFeedback] = useState<{ error: boolean; text: string } | null>(null)
    const [testResult, setTestResult] = useState<SearchTestResult | null>(null)

    async function changeKey(method: 'PUT' | 'DELETE') {
        const key = apiKey.trim()
        if (disabled || pending || (method === 'PUT' && !key)) return

        setPending(method)
        onSaving(true)
        setFeedback(null)
        setTestResult(null)
        setApiKey('')
        try {
            await requestVoid(
                `${SEARCH_SETTINGS_PATH}/providers/${encodeURIComponent(provider.provider_id)}/key`,
                {
                    method,
                    action: method === 'PUT' ? 'search-provider-key-update' : 'search-provider-key-delete',
                    ...(method === 'PUT' ? { jsonBody: { api_key: key } } : {}),
                    fallbackMessage: '웹 검색 API 키를 변경하지 못했습니다.',
                },
            )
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
            setPending(null)
            onSaving(false)
        }
    }

    async function runTestSearch() {
        if (disabled || pending || !provider.key_configured) return
        setPending('TEST')
        onSaving(true)
        setFeedback(null)
        setTestResult(null)
        try {
            const result = await requestJson<SearchTestResult>(
                `${SEARCH_SETTINGS_PATH}/providers/${encodeURIComponent(provider.provider_id)}/test`,
                {
                    method: 'POST',
                    action: 'search-provider-test',
                    jsonBody: {},
                    fallbackMessage: '테스트 검색을 완료하지 못했습니다.',
                },
            )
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
            setPending(null)
            onSaving(false)
        }
    }

    return (
        <article
            className={`provider-card${provider.key_configured ? ' provider-card--configured' : ''}`}
            aria-label={`${provider.label} 웹 검색 공급자 설정`}
        >
            <header className="provider-card-header">
                <div className="provider-card-title-group">
                    <h3 className="provider-card-title">{provider.label}</h3>
                    <span className="provider-card-id">{provider.provider_id}</span>
                </div>
                <Badge tone={provider.key_configured ? 'success' : 'warning'} dot>
                    {provider.key_configured ? '키 설정됨' : '미설정'}
                </Badge>
            </header>

            <form
                className="provider-key-form"
                onSubmit={(event) => {
                    event.preventDefault()
                    void changeKey('PUT')
                }}
            >
                <div className="settings-field">
                    <label htmlFor={inputId}>
                        {provider.key_configured
                            ? `${provider.label} API 키 교체`
                            : `${provider.label} API 키 등록`}
                    </label>
                    <input
                        id={inputId}
                        type="password"
                        autoComplete="new-password"
                        spellCheck={false}
                        maxLength={2048}
                        placeholder="검증 후 저장할 검색 API 키 입력"
                        value={apiKey}
                        disabled={disabled}
                        onChange={(event) => setApiKey(event.target.value)}
                    />
                </div>

                <div className="provider-card-actions">
                    <Button
                        type="submit"
                        variant="primary"
                        size="sm"
                        disabled={disabled || !apiKey.trim()}
                        isLoading={pending === 'PUT'}
                    >
                        {pending === 'PUT' ? '키 검증 중…' : '키 검증 후 저장'}
                    </Button>
                    <Button
                        variant="danger"
                        size="sm"
                        disabled={disabled || !provider.key_configured}
                        isLoading={pending === 'DELETE'}
                        onClick={() => setConfirmDeleteOpen(true)}
                    >
                        {pending === 'DELETE' ? '삭제 중…' : '키 삭제'}
                    </Button>
                </div>
            </form>

            {feedback && (
                <AlertBanner tone={feedback.error ? 'danger' : 'success'} compact>
                    {feedback.text}
                </AlertBanner>
            )}

            {testResult && testResult.sample_titles.length > 0 && (
                <p className="web-search-test-result">
                    샘플 결과: {testResult.sample_titles.join(' · ')}
                </p>
            )}

            <div className="provider-catalog-bar">
                <span className="provider-catalog-meta">
                    {provider.key_configured
                        ? '실제 쿼리로 검색 응답을 바로 점검할 수 있습니다.'
                        : '키를 등록하면 테스트 검색과 에이전트 웹 검색이 활성화됩니다.'}
                </span>
                <Button
                    variant="secondary"
                    size="sm"
                    disabled={!provider.key_configured || disabled || pending !== null}
                    isLoading={pending === 'TEST'}
                    onClick={() => void runTestSearch()}
                >
                    {pending === 'TEST' ? '검색 중…' : '테스트 검색'}
                </Button>
            </div>

            <ConfirmDialog
                open={confirmDeleteOpen}
                title={`${provider.label} API 키 삭제`}
                description={`${provider.label}에 저장된 웹 검색 API 키를 삭제할까요? 다른 검색 공급자 키가 없으면 에이전트 웹 검색이 비활성화됩니다.`}
                confirmLabel="API 키 삭제"
                cancelLabel="취소"
                confirmVariant="danger"
                isPending={pending === 'DELETE'}
                onConfirm={() => void changeKey('DELETE')}
                onCancel={() => setConfirmDeleteOpen(false)}
            />
        </article>
    )
}


/**
 * 웹 검색 공급자(Tavily·Brave) API 키 관리, 테스트 검색 및 역할별 기본 정책 설정 패널
 *
 * @returns 웹 검색 설정 패널 JSX 요소
 */
export function WebSearchSettingsPanel() {
    const prioritySelectId = useId()
    const [snapshot, setSnapshot] = useState<SearchSettingsSnapshot | null>(null)
    const [loadError, setLoadError] = useState('')
    const [primaryProvider, setPrimaryProvider] = useState<SearchProviderId>('tavily')
    const [maxResults, setMaxResults] = useState(5)
    const [timeoutSeconds, setTimeoutSeconds] = useState(10)
    const [extractEnabled, setExtractEnabled] = useState(true)
    const [extractMaxUrls, setExtractMaxUrls] = useState(3)
    const [extractMaxCharsPerUrl, setExtractMaxCharsPerUrl] = useState(3000)
    const [extractTotalMaxChars, setExtractTotalMaxChars] = useState(10000)
    const [maxRounds, setMaxRounds] = useState(2)
    const [maxTotalQueries, setMaxTotalQueries] = useState(6)
    const [maxPipelineSeconds, setMaxPipelineSeconds] = useState(90)
    const [roleDefaults, setRoleDefaults] = useState<Record<string, WebSearchMode>>({})
    const [busyKey, setBusyKey] = useState(false)
    const [savingPolicy, setSavingPolicy] = useState(false)
    const [policyFeedback, setPolicyFeedback] = useState<{ error: boolean; text: string } | null>(null)

    useEffect(() => {
        const controller = new AbortController()

        async function load() {
            try {
                const data = await requestJson<SearchSettingsSnapshot>(SEARCH_SETTINGS_PATH, {
                    signal: controller.signal,
                    fallbackMessage: '웹 검색 설정을 불러오지 못했습니다.',
                })
                if (controller.signal.aborted) return
                setSnapshot(data)
                setPrimaryProvider(data.provider_order[0] ?? 'tavily')
                setMaxResults(data.max_results)
                setTimeoutSeconds(data.timeout_seconds)
                setExtractEnabled(data.extract_enabled)
                setExtractMaxUrls(data.extract_max_urls)
                setExtractMaxCharsPerUrl(data.extract_max_chars_per_url)
                setExtractTotalMaxChars(data.extract_total_max_chars)
                setMaxRounds(data.max_rounds ?? 2)
                setMaxTotalQueries(data.max_total_queries ?? 6)
                setMaxPipelineSeconds(data.max_pipeline_seconds ?? 90)
                setRoleDefaults(
                    Object.fromEntries(data.roles.map((role) => [role.role_id, role.default_mode])),
                )
            } catch (error) {
                if (!controller.signal.aborted) {
                    setLoadError(getErrorMessage(error, '웹 검색 설정 조회 실패'))
                }
            }
        }

        void load()
        return () => controller.abort()
    }, [])

    function handleProviderKeySaved(providerId: SearchProviderId, configured: boolean) {
        setSnapshot((current) => current && ({
            ...current,
            providers: current.providers.map((entry) => entry.provider_id === providerId
                ? { ...entry, key_configured: configured }
                : entry),
        }))
    }

    async function savePolicy() {
        if (!snapshot || savingPolicy || busyKey) return

        const providerOrder: SearchProviderId[] = primaryProvider === 'tavily'
            ? ['tavily', 'brave']
            : ['brave', 'tavily']

        setSavingPolicy(true)
        setPolicyFeedback(null)
        try {
            await requestVoid(`${SEARCH_SETTINGS_PATH}/policy`, {
                method: 'PUT',
                action: 'search-policy-update',
                jsonBody: {
                    provider_order: providerOrder,
                    max_results: maxResults,
                    timeout_seconds: timeoutSeconds,
                    extract_enabled: extractEnabled,
                    extract_max_urls: extractMaxUrls,
                    extract_max_chars_per_url: extractMaxCharsPerUrl,
                    extract_total_max_chars: extractTotalMaxChars,
                    max_rounds: maxRounds,
                    max_total_queries: maxTotalQueries,
                    max_pipeline_seconds: maxPipelineSeconds,
                    role_defaults: roleDefaults,
                },
                fallbackMessage: '웹 검색 정책을 저장하지 못했습니다.',
            })
            setSnapshot((current) => current && ({
                ...current,
                provider_order: providerOrder,
                max_results: maxResults,
                timeout_seconds: timeoutSeconds,
                extract_enabled: extractEnabled,
                extract_max_urls: extractMaxUrls,
                extract_max_chars_per_url: extractMaxCharsPerUrl,
                extract_total_max_chars: extractTotalMaxChars,
                max_rounds: maxRounds,
                max_total_queries: maxTotalQueries,
                max_pipeline_seconds: maxPipelineSeconds,
                roles: current.roles.map((role) => ({
                    ...role,
                    default_mode: roleDefaults[role.role_id] ?? role.default_mode,
                })),
            }))
            logClientEvent('search_policy_saved', {
                area: 'settings',
                provider: primaryProvider,
                status: 'saved',
            })
            setPolicyFeedback({
                error: false,
                text: '웹 검색 우선순위와 역할별 기본 정책을 저장했습니다.',
            })
        } catch (error) {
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
            setSavingPolicy(false)
        }
    }

    const configuredCount = snapshot?.providers.filter((provider) => provider.key_configured).length ?? 0

    return (
        <Panel
            title="웹 검색 공급자 & 역할별 기본 정책"
            subtitle="모든 LLM 모델에서 최신 웹 정보를 검색·인용할 수 있도록 Tavily·Brave API 키와 역할별 기본 검색 모드를 설정합니다."
            actions={snapshot ? (
                <Badge tone={configuredCount > 0 ? 'success' : 'neutral'} dot mono>
                    연결됨 {configuredCount} / {snapshot.providers.length}
                </Badge>
            ) : undefined}
        >
            {loadError ? (
                <AlertBanner tone="danger" compact>{loadError}</AlertBanner>
            ) : !snapshot ? (
                <p className="model-settings-loading" role="status">
                    웹 검색 설정을 불러오는 중입니다.
                </p>
            ) : (
                <div className="web-search-settings-body">
                    <div className="provider-cards-grid">
                        {snapshot.providers.map((provider) => (
                            <SearchProviderKeyCard
                                key={provider.provider_id}
                                provider={provider}
                                disabled={busyKey || savingPolicy}
                                onSaving={setBusyKey}
                                onSaved={(configured) => handleProviderKeySaved(provider.provider_id, configured)}
                            />
                        ))}
                    </div>

                    <form
                        className="web-search-policy-card"
                        onSubmit={(event) => {
                            event.preventDefault()
                            void savePolicy()
                        }}
                    >
                        <fieldset className="role-model-fieldset" disabled={busyKey || savingPolicy}>
                            <div className="concurrency-summary-header">
                                <h3 className="concurrency-summary-title">검색 정책 및 역할별 기본 모드</h3>
                                <Badge tone="brand" mono>
                                    {primaryProvider === 'tavily' ? 'Tavily → Brave' : 'Brave → Tavily'}
                                </Badge>
                            </div>

                            <section className="web-search-policy-section" aria-label="기본 검색 설정">
                                <header className="web-search-section-header">
                                    <div className="web-search-section-heading">
                                        <h4 className="web-search-section-title">기본 검색 설정</h4>
                                        <p className="settings-field-hint">
                                            기본 검색 공급자 우선순위와 단일 검색 호출당 결과 수·제한 시간을 설정합니다.
                                        </p>
                                    </div>
                                </header>

                                <div className="web-search-policy-grid">
                                    <div className="settings-field">
                                        <label htmlFor={prioritySelectId}>기본 검색 공급자 우선순위</label>
                                        <select
                                            id={prioritySelectId}
                                            value={primaryProvider}
                                            onChange={(event) => {
                                                setPrimaryProvider(event.target.value as SearchProviderId)
                                                setPolicyFeedback(null)
                                            }}
                                        >
                                            <option value="tavily">Tavily 우선 (실패 시 Brave 자동 폴백)</option>
                                            <option value="brave">Brave Search 우선 (실패 시 Tavily 자동 폴백)</option>
                                        </select>
                                    </div>

                                    <div className="settings-field">
                                        <span className="settings-field-label">쿼리당 최대 결과 수</span>
                                        <div className="model-max-tokens-presets" role="group" aria-label="쿼리당 최대 결과 수">
                                            {MAX_RESULTS_PRESETS.map((preset) => (
                                                <button
                                                    key={preset}
                                                    type="button"
                                                    className="model-preset-chip"
                                                    aria-pressed={maxResults === preset}
                                                    onClick={() => {
                                                        setMaxResults(preset)
                                                        setPolicyFeedback(null)
                                                    }}
                                                >
                                                    {preset}건
                                                </button>
                                            ))}
                                        </div>
                                    </div>

                                    <div className="settings-field">
                                        <span className="settings-field-label">검색 제한 시간</span>
                                        <div className="model-max-tokens-presets" role="group" aria-label="검색 제한 시간">
                                            {TIMEOUT_PRESETS.map((preset) => (
                                                <button
                                                    key={preset}
                                                    type="button"
                                                    className="model-preset-chip"
                                                    aria-pressed={timeoutSeconds === preset}
                                                    onClick={() => {
                                                        setTimeoutSeconds(preset)
                                                        setPolicyFeedback(null)
                                                    }}
                                                >
                                                    {preset}초
                                                </button>
                                            ))}
                                        </div>
                                    </div>
                                </div>
                            </section>

                            <section className="web-search-policy-section" aria-label="상위 결과 본문 추출 설정">
                                <header className="web-search-section-header">
                                    <div className="web-search-section-heading">
                                        <h4 className="web-search-section-title">상위 결과 본문 추출 (Tavily /extract)</h4>
                                        <p className="settings-field-hint">
                                            상위 검색 결과 페이지의 실제 본문을 발췌해 정확도를 높입니다. Tavily 키 미등록·추출 실패 시 스니펫으로 자동 폴백됩니다.
                                        </p>
                                    </div>
                                    <div className="model-max-tokens-presets" role="group" aria-label="본문 추출 사용 여부">
                                        <button
                                            type="button"
                                            className="model-preset-chip"
                                            aria-pressed={extractEnabled}
                                            onClick={() => {
                                                setExtractEnabled(true)
                                                setPolicyFeedback(null)
                                            }}
                                        >
                                            사용
                                        </button>
                                        <button
                                            type="button"
                                            className="model-preset-chip"
                                            aria-pressed={!extractEnabled}
                                            onClick={() => {
                                                setExtractEnabled(false)
                                                setPolicyFeedback(null)
                                            }}
                                        >
                                            끄기
                                        </button>
                                    </div>
                                </header>

                                {extractEnabled && (
                                    <div className="web-search-policy-grid">
                                        <div className="settings-field">
                                            <span className="settings-field-label">최대 추출 URL 수</span>
                                            <div className="model-max-tokens-presets" role="group" aria-label="최대 추출 URL 수">
                                                {EXTRACT_MAX_URLS_PRESETS.map((preset) => (
                                                    <button
                                                        key={preset}
                                                        type="button"
                                                        className="model-preset-chip"
                                                        aria-pressed={extractMaxUrls === preset}
                                                        onClick={() => {
                                                            setExtractMaxUrls(preset)
                                                            setPolicyFeedback(null)
                                                        }}
                                                    >
                                                        {preset}건
                                                    </button>
                                                ))}
                                            </div>
                                        </div>

                                        <div className="settings-field">
                                            <span className="settings-field-label">URL당 본문 최대 길이</span>
                                            <div className="model-max-tokens-presets" role="group" aria-label="URL당 본문 최대 길이">
                                                {EXTRACT_CHARS_PER_URL_PRESETS.map((preset) => (
                                                    <button
                                                        key={preset}
                                                        type="button"
                                                        className="model-preset-chip"
                                                        aria-pressed={extractMaxCharsPerUrl === preset}
                                                        onClick={() => {
                                                            setExtractMaxCharsPerUrl(preset)
                                                            if (extractTotalMaxChars < preset) {
                                                                setExtractTotalMaxChars(preset)
                                                            }
                                                            setPolicyFeedback(null)
                                                        }}
                                                    >
                                                        {preset.toLocaleString()}자
                                                    </button>
                                                ))}
                                            </div>
                                        </div>

                                        <div className="settings-field">
                                            <span className="settings-field-label">전체 본문 총량 예산</span>
                                            <div className="model-max-tokens-presets" role="group" aria-label="전체 본문 총량 예산">
                                                {EXTRACT_TOTAL_CHARS_PRESETS.map((preset) => (
                                                    <button
                                                        key={preset}
                                                        type="button"
                                                        className="model-preset-chip"
                                                        disabled={preset < extractMaxCharsPerUrl}
                                                        aria-pressed={extractTotalMaxChars === preset}
                                                        onClick={() => {
                                                            setExtractTotalMaxChars(preset)
                                                            setPolicyFeedback(null)
                                                        }}
                                                    >
                                                        {preset.toLocaleString()}자
                                                    </button>
                                                ))}
                                            </div>
                                        </div>
                                    </div>
                                )}
                            </section>

                            <section className="web-search-policy-section" aria-label="다회전 재검색 루프 설정">
                                <header className="web-search-section-header">
                                    <div className="web-search-section-heading">
                                        <h4 className="web-search-section-title">다회전 재검색 루프</h4>
                                        <p className="settings-field-hint">
                                            1회는 단일 검색만 수행하며, 2~3회는 1차 결과를 검토해 부족한 정보를 자동으로 추가 검색합니다.
                                        </p>
                                    </div>
                                    <Badge tone="neutral" mono>
                                        최대 {maxRounds}회전 · 총 {maxTotalQueries}쿼리 · {maxPipelineSeconds}초
                                    </Badge>
                                </header>

                                <div className="web-search-policy-grid">
                                    <div className="settings-field">
                                        <span className="settings-field-label">최대 재검색 회전 수</span>
                                        <div className="model-max-tokens-presets" role="group" aria-label="최대 재검색 회전 수">
                                            {MAX_ROUNDS_PRESETS.map((preset) => (
                                                <button
                                                    key={preset}
                                                    type="button"
                                                    className="model-preset-chip"
                                                    aria-pressed={maxRounds === preset}
                                                    onClick={() => {
                                                        setMaxRounds(preset)
                                                        if (maxTotalQueries < preset) {
                                                            setMaxTotalQueries(preset)
                                                        }
                                                        setPolicyFeedback(null)
                                                    }}
                                                >
                                                    {preset}회
                                                </button>
                                            ))}
                                        </div>
                                    </div>

                                    <div className="settings-field">
                                        <span className="settings-field-label">작업당 총 쿼리 상한</span>
                                        <div className="model-max-tokens-presets" role="group" aria-label="작업당 총 쿼리 상한">
                                            {MAX_TOTAL_QUERIES_PRESETS.map((preset) => (
                                                <button
                                                    key={preset}
                                                    type="button"
                                                    className="model-preset-chip"
                                                    disabled={preset < maxRounds}
                                                    aria-pressed={maxTotalQueries === preset}
                                                    onClick={() => {
                                                        setMaxTotalQueries(preset)
                                                        setPolicyFeedback(null)
                                                    }}
                                                >
                                                    {preset}건
                                                </button>
                                            ))}
                                        </div>
                                    </div>

                                    <div className="settings-field">
                                        <span className="settings-field-label">조사 파이프라인 시간 예산</span>
                                        <div className="model-max-tokens-presets" role="group" aria-label="조사 파이프라인 시간 예산">
                                            {MAX_PIPELINE_SECONDS_PRESETS.map((preset) => (
                                                <button
                                                    key={preset}
                                                    type="button"
                                                    className="model-preset-chip"
                                                    aria-pressed={maxPipelineSeconds === preset}
                                                    onClick={() => {
                                                        setMaxPipelineSeconds(preset)
                                                        setPolicyFeedback(null)
                                                    }}
                                                >
                                                    {preset}초
                                                </button>
                                            ))}
                                        </div>
                                    </div>
                                </div>
                            </section>

                            <section className="web-search-policy-section" aria-label="역할별 기본 웹 검색 모드">
                                <header className="web-search-section-header">
                                    <div className="web-search-section-heading">
                                        <h4 className="web-search-section-title">역할별 기본 웹 검색 모드</h4>
                                        <p className="settings-field-hint">
                                            항상: 매 작업 시 웹 검색 수행 · 자동: 최신 정보가 필요하다고 판단될 때만 검색 · 끄기: 웹 검색 생략
                                        </p>
                                    </div>
                                </header>

                                <div className="web-search-roles-grid">
                                    {snapshot.roles.map((role) => {
                                        const currentMode = roleDefaults[role.role_id] ?? role.default_mode
                                        return (
                                            <div key={role.role_id} className="web-search-role-row">
                                                <Badge roleId={role.role_id}>{role.label}</Badge>
                                                <div
                                                    className="model-max-tokens-presets"
                                                    role="group"
                                                    aria-label={`${role.label} 기본 웹 검색 모드`}
                                                >
                                                    {MODE_OPTIONS.map((option) => (
                                                        <button
                                                            key={option.value}
                                                            type="button"
                                                            className="model-preset-chip"
                                                            aria-pressed={currentMode === option.value}
                                                            onClick={() => {
                                                                setRoleDefaults((prev) => ({
                                                                    ...prev,
                                                                    [role.role_id]: option.value,
                                                                }))
                                                                setPolicyFeedback(null)
                                                            }}
                                                        >
                                                            {option.label}
                                                        </button>
                                                    ))}
                                                </div>
                                            </div>
                                        )
                                    })}
                                </div>
                            </section>

                            <div className="role-model-save-bar">
                                <p className="role-model-save-note">
                                    저장 시 config/search.yaml에 반영되며 워커 재시작 없이 다음 작업부터 적용됩니다.
                                </p>
                                <Button
                                    type="submit"
                                    variant="primary"
                                    isLoading={savingPolicy}
                                >
                                    {savingPolicy ? '저장 중…' : '웹 검색 정책 저장'}
                                </Button>
                            </div>
                        </fieldset>

                        {policyFeedback && (
                            <AlertBanner tone={policyFeedback.error ? 'danger' : 'success'} compact>
                                {policyFeedback.text}
                            </AlertBanner>
                        )}
                    </form>
                </div>
            )}
        </Panel>
    )
}
