import { useCallback, useEffect, useId, useRef, useState } from 'react'

import { AlertBanner, Badge, Button, ConfirmDialog, Panel } from '../../shared/ui'
import './ModelSettings.css'


const settingsPath = '/api/model-settings'
const CUSTOM_MODEL_OPTION = '__custom__'
const MIN_MODEL_MAX_TOKENS = 128
const MAX_MODEL_MAX_TOKENS = 131072

const MODEL_ID_PATTERN = /^[A-Za-z0-9][A-Za-z0-9._:/-]*$/

const MAX_TOKENS_PRESETS: readonly { value: number | null; label: string }[] = [
    { value: null, label: '기본값' },
    { value: 4096, label: '4,096' },
    { value: 8192, label: '8,192' },
    { value: 16384, label: '16,384' },
    { value: 32768, label: '32,768' },
]

type Model = { provider: string; model_id: string; max_tokens?: number | null }
type Models = { primary: Model; fallback: Model | null }
type RoleSettings = {
    role_id: string
    label: string
    max_parallel_runs: number
    seat_count: number
    models: Models
}
type Provider = {
    provider_id: string
    label: string
    key_configured: boolean
    model_max_parallel_runs: Record<string, number>
}
type Settings = {
    max_concurrent_tasks: number
    providers: Provider[]
    roles: RoleSettings[]
}

type ParsedMaxTokens =
    | { valid: true; value: number | null }
    | { valid: false; value: null; message: string }

type ParsedInteger =
    | { valid: true; value: number }
    | { valid: false; value: null; message: string }

type ModelLimitDraftRow = {
    key: string
    provider: string
    modelId: string
    limitInput: string
}

async function requestError(response: Response, fallback: string) {
    const payload = await response.json().catch(() => null)
    return new Error(typeof payload?.detail === 'string' ? payload.detail : fallback)
}

function normalizedModelId(model: Model) {
    const id = model.model_id.trim()
    return model.provider === 'gemini' ? id.replace(/^models\//, '') : id
}

function formatMaxTokensDraft(maxTokens: number | null | undefined): string {
    return typeof maxTokens === 'number' && Number.isInteger(maxTokens) ? String(maxTokens) : ''
}

function parseMaxTokensInput(raw: string): ParsedMaxTokens {
    const trimmed = raw.trim()
    if (!trimmed) return { valid: true, value: null }

    if (!/^\d+$/.test(trimmed)) {
        return {
            valid: false,
            value: null,
            message: `${MIN_MODEL_MAX_TOKENS.toLocaleString()} ~ ${MAX_MODEL_MAX_TOKENS.toLocaleString()} 사이의 정수로 입력하거나 비워 두세요.`,
        }
    }

    const parsed = Number(trimmed)
    if (!Number.isSafeInteger(parsed) || parsed < MIN_MODEL_MAX_TOKENS || parsed > MAX_MODEL_MAX_TOKENS) {
        return {
            valid: false,
            value: null,
            message: `${MIN_MODEL_MAX_TOKENS.toLocaleString()} ~ ${MAX_MODEL_MAX_TOKENS.toLocaleString()} 범위로 입력해 주세요.`,
        }
    }

    return { valid: true, value: parsed }
}

function parseIntegerInput(raw: string, min: number, max?: number): ParsedInteger {
    const trimmed = raw.trim()
    if (!trimmed || !/^\d+$/.test(trimmed)) {
        return {
            valid: false,
            value: null,
            message: max !== undefined
                ? `${min} ~ ${max} 사이의 정수로 입력해 주세요.`
                : `${min} 이상의 정수로 입력해 주세요.`,
        }
    }

    const parsed = Number(trimmed)
    if (!Number.isSafeInteger(parsed) || parsed < min || (max !== undefined && parsed > max)) {
        return {
            valid: false,
            value: null,
            message: max !== undefined
                ? `${min} ~ ${max} 범위로 입력해 주세요.`
                : `${min} 이상으로 입력해 주세요.`,
        }
    }

    return { valid: true, value: parsed }
}


export function ModelSettings() {
    const [settings, setSettings] = useState<Settings | null>(null)
    const [roleId, setRoleId] = useState('')
    const [loadError, setLoadError] = useState('')
    const [catalogs, setCatalogs] = useState<Record<string, string[]>>({})
    const [catalogFeedback, setCatalogFeedback] = useState<{ error: boolean; text: string } | null>(null)
    const [loadingCatalogs, setLoadingCatalogs] = useState<ReadonlySet<string>>(() => new Set())
    const [savingKey, setSavingKey] = useState(false)
    const [savingScheduler, setSavingScheduler] = useState(false)
    const [saving, setSaving] = useState(false)
    const catalogControllers = useRef<Map<string, AbortController>>(new Map())

    const fetchProviderCatalog = useCallback(async (
        provider: Pick<Provider, 'provider_id' | 'label'>,
        options: { silent?: boolean } = {},
    ) => {
        const { silent = false } = options
        catalogControllers.current.get(provider.provider_id)?.abort()
        const controller = new AbortController()
        catalogControllers.current.set(provider.provider_id, controller)

        setLoadingCatalogs((current) => new Set([...current, provider.provider_id]))
        if (!silent) setCatalogFeedback(null)

        try {
            const response = await fetch(`${settingsPath}/${encodeURIComponent(provider.provider_id)}/models`, {
                cache: 'no-store',
                signal: controller.signal,
            })
            if (!response.ok) throw await requestError(response, '모델 목록을 불러오지 못했습니다.')
            const ids: string[] = await response.json()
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
                    text: error instanceof Error ? error.message : '모델 목록 조회 실패',
                })
            }
        } finally {
            if (catalogControllers.current.get(provider.provider_id) === controller) {
                catalogControllers.current.delete(provider.provider_id)
            }
            setLoadingCatalogs((current) => {
                if (!current.has(provider.provider_id)) return current
                const next = new Set(current)
                next.delete(provider.provider_id)
                return next
            })
        }
    }, [])

    useEffect(() => {
        const controller = new AbortController()
        const activeCatalogControllers = catalogControllers.current

        async function load() {
            try {
                const response = await fetch(settingsPath, { cache: 'no-store', signal: controller.signal })
                if (!response.ok) throw await requestError(response, '모델 설정을 불러오지 못했습니다.')
                const data: Settings = await response.json()
                if (controller.signal.aborted) return
                setSettings(data)
                setRoleId(data.roles[0]?.role_id ?? '')

                for (const provider of data.providers) {
                    if (provider.key_configured) {
                        void fetchProviderCatalog(provider, { silent: true })
                    }
                }
            } catch (error) {
                if (!controller.signal.aborted) {
                    setLoadError(error instanceof Error ? error.message : '모델 설정 조회 실패')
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

    function updateKeyStatus(provider: Provider, configured: boolean) {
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

    if (loadError) {
        return (
            <div className="model-settings-layout">
                <AlertBanner tone="danger" title="모델 설정을 불러오지 못했습니다">
                    {loadError}
                </AlertBanner>
            </div>
        )
    }

    if (!settings) {
        return (
            <div className="model-settings-layout">
                <p className="model-settings-loading" role="status">
                    공급자 및 역할별 모델 설정을 불러오는 중입니다.
                </p>
            </div>
        )
    }

    const configuredCount = settings.providers.filter((provider) => provider.key_configured).length
    const role = settings.roles.find((entry) => entry.role_id === roleId) ?? settings.roles[0] ?? null

    return (
        <div className="model-settings-layout">
            <Panel
                title="공급자 & API 키"
                subtitle="외부 LLM 공급자 API 키를 검증·저장하고 사용 가능한 모델 후보 목록을 조회합니다."
                actions={(
                    <Badge tone={configuredCount > 0 ? 'success' : 'warning'} dot mono>
                        연결됨 {configuredCount} / {settings.providers.length}
                    </Badge>
                )}
            >
                <div className="provider-section-body">
                    <div className="provider-cards-grid">
                        {settings.providers.map((provider) => (
                            <ProviderKeyCard
                                key={provider.provider_id}
                                provider={provider}
                                catalogCount={catalogs[provider.provider_id]?.length ?? 0}
                                isLoadingCatalog={loadingCatalogs.has(provider.provider_id)}
                                disabled={savingKey}
                                onSaving={setSavingKey}
                                onSaved={(configured) => updateKeyStatus(provider, configured)}
                                onLoadCatalog={() => void fetchProviderCatalog(provider)}
                            />
                        ))}
                    </div>

                    {catalogFeedback && (
                        <AlertBanner tone={catalogFeedback.error ? 'danger' : 'info'} compact>
                            {catalogFeedback.text}
                        </AlertBanner>
                    )}
                </div>
            </Panel>

            <SchedulerLimitsPanel
                settings={settings}
                catalogs={catalogs}
                disabled={savingScheduler}
                onSaving={setSavingScheduler}
                onSaved={({ maxConcurrentTasks, providerModelLimits }) => setSettings((current) => current && ({
                    ...current,
                    max_concurrent_tasks: maxConcurrentTasks,
                    providers: current.providers.map((provider) => ({
                        ...provider,
                        model_max_parallel_runs: providerModelLimits[provider.provider_id] ?? {},
                    })),
                }))}
            />

            <Panel
                title="역할별 모델 & 동시 실행 한도"
                subtitle="에이전트 역할마다 동시 실행 한도(0~배정 좌석 수)와 주·예비 모델, 최대 출력 토큰을 지정합니다."
                actions={(
                    <Badge tone="brand" mono>
                        오피스 전역 최대 {settings.max_concurrent_tasks}건
                    </Badge>
                )}
            >
                <div className="role-section-body">
                    <div className="role-selector-grid" role="group" aria-label="에이전트 역할 선택">
                        {settings.roles.map((entry) => {
                            const selected = entry.role_id === role?.role_id
                            const maxTokens = entry.models.primary.max_tokens
                            return (
                                <button
                                    key={entry.role_id}
                                    type="button"
                                    className="role-selector-card"
                                    aria-pressed={selected}
                                    disabled={saving}
                                    onClick={() => setRoleId(entry.role_id)}
                                >
                                    <div className="role-selector-top">
                                        <Badge roleId={entry.role_id}>{entry.label}</Badge>
                                        <span className="role-selector-limit">
                                            최대 {entry.max_parallel_runs}/{entry.seat_count}건{maxTokens ? ` · ${maxTokens.toLocaleString()}tok` : ''}
                                        </span>
                                    </div>
                                    <span
                                        className="role-selector-model"
                                        title={`${entry.models.primary.provider} · ${entry.models.primary.model_id}`}
                                    >
                                        {entry.models.primary.model_id || '모델 미지정'}
                                    </span>
                                </button>
                            )
                        })}
                    </div>

                    {role && (
                        <>
                            <RoleParallelLimitCard
                                key={`limit-${role.role_id}`}
                                role={role}
                                disabled={saving}
                                onSaving={setSaving}
                                onSaved={(maxParallelRuns) => setSettings((current) => current && ({
                                    ...current,
                                    roles: current.roles.map((entry) => entry.role_id === role.role_id
                                        ? { ...entry, max_parallel_runs: maxParallelRuns }
                                        : entry),
                                }))}
                            />

                            <RoleModelForm
                                key={role.role_id}
                                role={role}
                                settings={settings}
                                catalogs={catalogs}
                                loadingCatalogs={loadingCatalogs}
                                onRefreshCatalog={(provider) => void fetchProviderCatalog(provider)}
                                onSaving={setSaving}
                                onSaved={(models) => setSettings((current) => current && ({
                                    ...current,
                                    roles: current.roles.map((entry) => entry.role_id === role.role_id ? { ...entry, models } : entry),
                                }))}
                            />
                        </>
                    )}
                </div>
            </Panel>
        </div>
    )
}


function ProviderKeyCard({
    provider,
    catalogCount,
    isLoadingCatalog,
    disabled,
    onSaving,
    onSaved,
    onLoadCatalog,
}: {
    provider: Provider
    catalogCount: number
    isLoadingCatalog: boolean
    disabled: boolean
    onSaving: (saving: boolean) => void
    onSaved: (configured: boolean) => void
    onLoadCatalog: () => void
}) {
    const inputId = useId()
    const [apiKey, setApiKey] = useState('')
    const [pending, setPending] = useState<'PUT' | 'DELETE' | null>(null)
    const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false)
    const [feedback, setFeedback] = useState<{ error: boolean; text: string } | null>(null)

    async function changeKey(method: 'PUT' | 'DELETE') {
        const key = apiKey.trim()
        if (disabled || pending || (method === 'PUT' && !key)) return

        setPending(method)
        onSaving(true)
        setFeedback(null)
        setApiKey('')
        try {
            const response = await fetch(`${settingsPath}/providers/${encodeURIComponent(provider.provider_id)}/key`, {
                method,
                ...(method === 'PUT' ? {
                    headers: { 'Content-Type': 'application/json', 'X-Office-Action': 'provider-key-update' },
                    body: JSON.stringify({ api_key: key }),
                } : { headers: { 'X-Office-Action': 'provider-key-delete' } }),
            })
            if (!response.ok) throw await requestError(response, 'API 키를 변경하지 못했습니다.')
            setConfirmDeleteOpen(false)
            onSaved(method === 'PUT')
            setFeedback({
                error: false,
                text: method === 'PUT'
                    ? '키를 검증하고 저장했습니다. 새 요청부터 적용됩니다.'
                    : 'API 키를 삭제했습니다.',
            })
        } catch (error) {
            setConfirmDeleteOpen(false)
            setFeedback({ error: true, text: error instanceof Error ? error.message : 'API 키 변경 실패' })
        } finally {
            setPending(null)
            onSaving(false)
        }
    }

    return (
        <article
            className={`provider-card${provider.key_configured ? ' provider-card--configured' : ''}`}
            aria-label={`${provider.label} 공급자 설정`}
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
                        {provider.key_configured ? `${provider.label} API 키 교체` : `${provider.label} API 키 등록`}
                    </label>
                    <input
                        id={inputId}
                        type="password"
                        autoComplete="new-password"
                        spellCheck={false}
                        maxLength={2048}
                        placeholder="검증 후 암호화 저장할 API 키 입력"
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

            <div className="provider-catalog-bar">
                <span className="provider-catalog-meta">
                    {isLoadingCatalog
                        ? '모델 후보 목록을 불러오는 중입니다…'
                        : catalogCount > 0
                            ? `모델 후보 ${catalogCount}개 로드됨`
                            : provider.key_configured
                                ? '모델 후보 목록을 조회할 수 있습니다.'
                                : '키를 등록하면 모델 목록을 조회할 수 있습니다.'}
                </span>
                <Button
                    variant="secondary"
                    size="sm"
                    disabled={!provider.key_configured || disabled || isLoadingCatalog}
                    isLoading={isLoadingCatalog}
                    onClick={onLoadCatalog}
                >
                    {isLoadingCatalog ? '목록 조회 중…' : (catalogCount > 0 ? '목록 새로고침' : '모델 목록 조회')}
                </Button>
            </div>

            <ConfirmDialog
                open={confirmDeleteOpen}
                title={`${provider.label} API 키 삭제`}
                description={`${provider.label}에 저장된 API 키를 삭제할까요? 삭제 후에는 새 키를 다시 등록하기 전까지 이 공급자의 모델을 호출할 수 없습니다.`}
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


function SchedulerLimitsPanel({
    settings,
    catalogs,
    disabled,
    onSaving,
    onSaved,
}: {
    settings: Settings
    catalogs: Record<string, string[]>
    disabled: boolean
    onSaving: (saving: boolean) => void
    onSaved: (next: {
        maxConcurrentTasks: number
        providerModelLimits: Record<string, Record<string, number>>
    }) => void
}) {
    const globalLimitInputId = useId()
    const globalLimitHintId = useId()
    const datalistPrefix = useId()
    const nextRowKey = useRef(0)

    const [maxConcurrentInput, setMaxConcurrentInput] = useState(
        () => String(settings.max_concurrent_tasks),
    )
    const [rows, setRows] = useState<ModelLimitDraftRow[]>(() => {
        const initial: ModelLimitDraftRow[] = []
        let index = 0
        for (const provider of settings.providers) {
            for (const [modelId, limit] of Object.entries(provider.model_max_parallel_runs)) {
                index += 1
                initial.push({
                    key: `initial-${index}`,
                    provider: provider.provider_id,
                    modelId,
                    limitInput: String(limit),
                })
            }
        }
        return initial
    })
    const [pending, setPending] = useState(false)
    const [feedback, setFeedback] = useState<{ error: boolean; text: string } | null>(null)

    const totalSeatCount = settings.roles.reduce((sum, role) => sum + role.seat_count, 0)
    const globalPresets = Array.from(
        new Set([1, 2, 4, 6, totalSeatCount].filter((value) => value >= 1)),
    ).sort((a, b) => a - b)

    const parsedGlobal = parseIntegerInput(maxConcurrentInput, 1)

    const suggestedModelsByProvider: Record<string, string[]> = {}
    for (const provider of settings.providers) {
        const suggestions = new Set<string>(catalogs[provider.provider_id] ?? [])
        for (const role of settings.roles) {
            if (role.models.primary.provider === provider.provider_id && role.models.primary.model_id) {
                suggestions.add(normalizedModelId(role.models.primary))
            }
            if (role.models.fallback?.provider === provider.provider_id && role.models.fallback.model_id) {
                suggestions.add(normalizedModelId(role.models.fallback))
            }
        }
        suggestedModelsByProvider[provider.provider_id] = Array.from(suggestions)
    }

    const normalizedRowKeys = new Map<string, number>()
    const rowValidations = rows.map((row) => {
        const canonicalId = normalizedModelId({ provider: row.provider, model_id: row.modelId })
        const parsedLimit = parseIntegerInput(row.limitInput, 0)
        let modelError: string | null = null
        if (!canonicalId) {
            modelError = '모델 ID를 입력해 주세요.'
        } else if (!MODEL_ID_PATTERN.test(canonicalId)) {
            modelError = '공백 없는 유효한 모델 ID를 입력해 주세요.'
        } else {
            const compositeKey = `${row.provider}::${canonicalId}`
            normalizedRowKeys.set(compositeKey, (normalizedRowKeys.get(compositeKey) ?? 0) + 1)
        }
        return { canonicalId, parsedLimit, modelError }
    })

    const duplicateKeys = new Set(
        Array.from(normalizedRowKeys.entries())
            .filter(([, count]) => count > 1)
            .map(([compositeKey]) => compositeKey),
    )

    const rowsWithErrors = rows.map((row, index) => {
        const validation = rowValidations[index]
        const compositeKey = `${row.provider}::${validation.canonicalId}`
        const modelError = validation.modelError
            ?? (duplicateKeys.has(compositeKey) ? '같은 공급자에 중복된 모델 ID가 있습니다.' : null)
        const limitError = validation.parsedLimit.valid ? null : validation.parsedLimit.message
        return {
            ...validation,
            modelError,
            limitError,
        }
    })

    const canSave = parsedGlobal.valid
        && rowsWithErrors.every((entry) => entry.modelError === null && entry.limitError === null)

    function addModelLimitRow() {
        nextRowKey.current += 1
        const defaultProvider = settings.providers[0]?.provider_id ?? 'nvidia'
        setRows((current) => [
            ...current,
            {
                key: `row-${nextRowKey.current}`,
                provider: defaultProvider,
                modelId: '',
                limitInput: '1',
            },
        ])
        setFeedback(null)
    }

    function updateRow(key: string, patch: Partial<Omit<ModelLimitDraftRow, 'key'>>) {
        setRows((current) => current.map((row) => row.key === key ? { ...row, ...patch } : row))
        setFeedback(null)
    }

    function removeRow(key: string) {
        setRows((current) => current.filter((row) => row.key !== key))
        setFeedback(null)
    }

    async function saveScheduler() {
        if (!canSave || !parsedGlobal.valid || disabled || pending) return

        const providerModelLimits: Record<string, Record<string, number>> = {}
        const normalizedRows: ModelLimitDraftRow[] = []
        for (let index = 0; index < rows.length; index += 1) {
            const row = rows[index]
            const validation = rowsWithErrors[index]
            if (!validation.parsedLimit.valid) return
            if (!providerModelLimits[row.provider]) {
                providerModelLimits[row.provider] = {}
            }
            providerModelLimits[row.provider][validation.canonicalId] = validation.parsedLimit.value
            normalizedRows.push({
                ...row,
                modelId: validation.canonicalId,
                limitInput: String(validation.parsedLimit.value),
            })
        }

        setPending(true)
        onSaving(true)
        setFeedback(null)
        try {
            const response = await fetch(`${settingsPath}/scheduler`, {
                method: 'PUT',
                headers: {
                    'Content-Type': 'application/json',
                    'X-Office-Action': 'scheduler-settings-update',
                },
                body: JSON.stringify({
                    max_concurrent_tasks: parsedGlobal.value,
                    provider_model_max_parallel_runs: providerModelLimits,
                }),
            })
            if (!response.ok) throw await requestError(response, '동시 실행 한도를 저장하지 못했습니다.')
            setMaxConcurrentInput(String(parsedGlobal.value))
            setRows(normalizedRows)
            onSaved({
                maxConcurrentTasks: parsedGlobal.value,
                providerModelLimits,
            })
            setFeedback({
                error: false,
                text: '전역 및 모델별 동시 실행 한도를 저장했습니다. 새 작업 점유부터 바로 적용됩니다.',
            })
        } catch (error) {
            setFeedback({
                error: true,
                text: error instanceof Error ? error.message : '동시 실행 한도 저장 실패',
            })
        } finally {
            setPending(false)
            onSaving(false)
        }
    }

    return (
        <Panel
            title="전역 · 모델별 동시 실행 한도"
            subtitle="오피스 전체에서 동시에 실행할 최대 작업 수와 특정 모델의 동시 실행 상한을 바로 수정·저장합니다."
            actions={(
                <Badge tone="brand" mono>
                    전역 {settings.max_concurrent_tasks}건 · 모델 규칙 {rows.length}건
                </Badge>
            )}
        >
            <form
                className="scheduler-limits-form"
                onSubmit={(event) => {
                    event.preventDefault()
                    void saveScheduler()
                }}
            >
                <fieldset className="role-model-fieldset" disabled={disabled || pending}>
                    <div className="scheduler-global-card">
                        <div className="settings-field">
                            <div className="settings-field-label-row">
                                <label htmlFor={globalLimitInputId}>오피스 전역 동시 실행 한도 (max_concurrent_tasks)</label>
                                <Badge tone="neutral" mono>
                                    전체 배정 좌석 {totalSeatCount}석
                                </Badge>
                            </div>

                            <div className="limit-inline-controls">
                                <div className="model-max-tokens-presets" role="group" aria-label="전역 동시 실행 한도 빠른 프리셋">
                                    {globalPresets.map((preset) => {
                                        const pressed = parsedGlobal.valid && parsedGlobal.value === preset
                                        return (
                                            <button
                                                key={preset}
                                                type="button"
                                                className="model-preset-chip"
                                                aria-pressed={pressed}
                                                onClick={() => {
                                                    setMaxConcurrentInput(String(preset))
                                                    setFeedback(null)
                                                }}
                                            >
                                                {preset}건{preset === totalSeatCount ? ' (전체)' : ''}
                                            </button>
                                        )
                                    })}
                                </div>

                                <div className="limit-number-input-group">
                                    <input
                                        id={globalLimitInputId}
                                        className="limit-number-input"
                                        type="number"
                                        min={1}
                                        step={1}
                                        value={maxConcurrentInput}
                                        aria-invalid={!parsedGlobal.valid || undefined}
                                        aria-describedby={globalLimitHintId}
                                        onChange={(event) => {
                                            setMaxConcurrentInput(event.target.value)
                                            setFeedback(null)
                                        }}
                                    />
                                    <span className="limit-number-unit">건</span>
                                </div>
                            </div>

                            {!parsedGlobal.valid ? (
                                <p id={globalLimitHintId} className="settings-field-error" role="alert">
                                    {parsedGlobal.message}
                                </p>
                            ) : (
                                <p id={globalLimitHintId} className="settings-field-hint">
                                    모든 워커가 공유하는 전체 동시 작업 상한입니다. 실제 동시 실행 수는 전역·역할·모델별 한도와 빈 좌석 수 중 가장 작은 값으로 제한됩니다.
                                </p>
                            )}
                        </div>
                    </div>

                    <div className="scheduler-model-limits-card">
                        <header className="scheduler-model-limits-header">
                            <div className="scheduler-model-limits-heading">
                                <h3 className="concurrency-summary-title">모델별 동시 실행 한도</h3>
                                <p className="settings-field-hint">
                                    목록에 없는 모델은 전역 한도를 따릅니다. 한도를 0으로 지정하면 해당 모델의 새 작업 점유를 일시 중지합니다.
                                </p>
                            </div>
                            <Button variant="secondary" size="sm" onClick={addModelLimitRow}>
                                + 모델 한도 추가
                            </Button>
                        </header>

                        {rows.length === 0 ? (
                            <p className="scheduler-model-empty">
                                지정된 모델별 한도가 없습니다. 필요한 경우 모델 한도를 추가해 특정 모델의 동시 호출 수를 제한할 수 있습니다.
                            </p>
                        ) : (
                            <div className="scheduler-model-rows">
                                {rows.map((row, index) => {
                                    const validation = rowsWithErrors[index]
                                    const listId = `${datalistPrefix}-${row.provider}`
                                    return (
                                        <div key={row.key} className="scheduler-model-row">
                                            <div className="settings-field">
                                                <label htmlFor={`${row.key}-provider`}>공급자</label>
                                                <select
                                                    id={`${row.key}-provider`}
                                                    value={row.provider}
                                                    onChange={(event) => updateRow(row.key, { provider: event.target.value })}
                                                >
                                                    {settings.providers.map((provider) => (
                                                        <option key={provider.provider_id} value={provider.provider_id}>
                                                            {provider.label}
                                                        </option>
                                                    ))}
                                                </select>
                                            </div>

                                            <div className="settings-field">
                                                <label htmlFor={`${row.key}-model`}>모델 ID</label>
                                                <input
                                                    id={`${row.key}-model`}
                                                    list={listId}
                                                    value={row.modelId}
                                                    maxLength={200}
                                                    placeholder="예: moonshotai/kimi-k3.1-pro"
                                                    aria-invalid={validation.modelError !== null || undefined}
                                                    onChange={(event) => updateRow(row.key, { modelId: event.target.value })}
                                                />
                                                {validation.modelError && (
                                                    <p className="settings-field-error" role="alert">{validation.modelError}</p>
                                                )}
                                            </div>

                                            <div className="settings-field scheduler-model-limit-field">
                                                <label htmlFor={`${row.key}-limit`}>최대 건수</label>
                                                <input
                                                    id={`${row.key}-limit`}
                                                    type="number"
                                                    min={0}
                                                    step={1}
                                                    value={row.limitInput}
                                                    aria-invalid={validation.limitError !== null || undefined}
                                                    onChange={(event) => updateRow(row.key, { limitInput: event.target.value })}
                                                />
                                                {validation.limitError && (
                                                    <p className="settings-field-error" role="alert">{validation.limitError}</p>
                                                )}
                                            </div>

                                            <div className="scheduler-model-row-remove">
                                                <Button
                                                    variant="ghost"
                                                    size="sm"
                                                    onClick={() => removeRow(row.key)}
                                                >
                                                    삭제
                                                </Button>
                                            </div>
                                        </div>
                                    )
                                })}
                            </div>
                        )}

                        {settings.providers.map((provider) => (
                            <datalist key={provider.provider_id} id={`${datalistPrefix}-${provider.provider_id}`}>
                                {(suggestedModelsByProvider[provider.provider_id] ?? []).map((id) => (
                                    <option key={id} value={id} />
                                ))}
                            </datalist>
                        ))}
                    </div>

                    <div className="role-model-save-bar">
                        <p className="role-model-save-note">
                            저장 시 config/scheduler.yaml에 반영되며 워커 재시작 없이 다음 폴링부터 적용됩니다.
                        </p>
                        <Button
                            type="submit"
                            variant="primary"
                            disabled={!canSave || disabled}
                            isLoading={pending}
                        >
                            {pending ? '저장 중…' : '동시 실행 한도 저장'}
                        </Button>
                    </div>
                </fieldset>

                {feedback && (
                    <AlertBanner tone={feedback.error ? 'danger' : 'success'} compact>
                        {feedback.text}
                    </AlertBanner>
                )}
            </form>
        </Panel>
    )
}


function RoleParallelLimitCard({
    role,
    disabled,
    onSaving,
    onSaved,
}: {
    role: RoleSettings
    disabled: boolean
    onSaving: (saving: boolean) => void
    onSaved: (maxParallelRuns: number) => void
}) {
    const labelId = useId()
    const hintId = useId()
    const [selectedLimit, setSelectedLimit] = useState(role.max_parallel_runs)
    const [pending, setPending] = useState(false)
    const [feedback, setFeedback] = useState<{ error: boolean; text: string } | null>(null)

    const seatPresets = Array.from({ length: role.seat_count + 1 }, (_, index) => index)
    const isDirty = selectedLimit !== role.max_parallel_runs

    async function saveRoleLimit() {
        if (disabled || pending) return
        setPending(true)
        onSaving(true)
        setFeedback(null)
        try {
            const response = await fetch(
                `${settingsPath}/roles/${encodeURIComponent(role.role_id)}/parallel-limit`,
                {
                    method: 'PUT',
                    headers: {
                        'Content-Type': 'application/json',
                        'X-Office-Action': 'role-parallel-limit-update',
                    },
                    body: JSON.stringify({ max_parallel_runs: selectedLimit }),
                },
            )
            if (!response.ok) throw await requestError(response, '역할 동시 실행 한도를 저장하지 못했습니다.')
            onSaved(selectedLimit)
            setFeedback({
                error: false,
                text: `${role.label} 역할의 동시 실행 한도를 ${selectedLimit}건으로 저장했습니다.`,
            })
        } catch (error) {
            setFeedback({
                error: true,
                text: error instanceof Error ? error.message : '역할 동시 실행 한도 저장 실패',
            })
        } finally {
            setPending(false)
            onSaving(false)
        }
    }

    return (
        <form
            className="role-parallel-limit-card"
            onSubmit={(event) => {
                event.preventDefault()
                void saveRoleLimit()
            }}
        >
            <fieldset className="role-parallel-limit-fieldset" disabled={disabled || pending}>
                <div className="concurrency-summary-header">
                    <div className="provider-card-title-group">
                        <h3 className="concurrency-summary-title">{role.label} 역할 동시 실행 한도</h3>
                        <Badge roleId={role.role_id}>{role.label}</Badge>
                    </div>
                    <Badge tone="neutral" mono>
                        현재 {role.max_parallel_runs} / {role.seat_count}석
                    </Badge>
                </div>

                <div className="settings-field">
                    <span id={labelId} className="settings-field-label">
                        동시 실행 한도 (0 ~ {role.seat_count})
                    </span>
                    <div
                        className="model-max-tokens-presets"
                        role="group"
                        aria-labelledby={labelId}
                        aria-describedby={hintId}
                    >
                        {seatPresets.map((value) => {
                            const pressed = selectedLimit === value
                            return (
                                <button
                                    key={value}
                                    type="button"
                                    className="model-preset-chip"
                                    aria-pressed={pressed}
                                    onClick={() => {
                                        setSelectedLimit(value)
                                        setFeedback(null)
                                    }}
                                >
                                    {value === 0 ? '0 (중지)' : `${value}건`}
                                </button>
                            )
                        })}
                    </div>
                </div>

                <div className="role-parallel-limit-footer">
                    <p id={hintId} className="settings-field-hint">
                        0으로 지정하면 새 작업 점유를 일시 중지합니다. 배정된 좌석 수({role.seat_count}석) 이하로 설정할 수 있습니다.
                    </p>

                    <Button
                        type="submit"
                        variant={isDirty ? 'primary' : 'secondary'}
                        size="sm"
                        disabled={disabled}
                        isLoading={pending}
                    >
                        {pending ? '저장 중…' : `${role.label} 한도 저장`}
                    </Button>
                </div>
            </fieldset>

            {feedback && (
                <AlertBanner tone={feedback.error ? 'danger' : 'success'} compact>
                    {feedback.text}
                </AlertBanner>
            )}
        </form>
    )
}


function RoleModelForm({
    role,
    settings,
    catalogs,
    loadingCatalogs,
    onRefreshCatalog,
    onSaving,
    onSaved,
}: {
    role: RoleSettings
    settings: Settings
    catalogs: Record<string, string[]>
    loadingCatalogs: ReadonlySet<string>
    onRefreshCatalog: (provider: Provider) => void
    onSaving: (saving: boolean) => void
    onSaved: (models: Models) => void
}) {
    const [primary, setPrimary] = useState(role.models.primary)
    const [fallback, setFallback] = useState(role.models.fallback)
    const [primaryMaxTokensInput, setPrimaryMaxTokensInput] = useState(
        () => formatMaxTokensDraft(role.models.primary.max_tokens),
    )
    const [fallbackMaxTokensInput, setFallbackMaxTokensInput] = useState(
        () => formatMaxTokensDraft(role.models.fallback?.max_tokens),
    )
    const [saving, setSaving] = useState(false)
    const [testingSlot, setTestingSlot] = useState<'primary' | 'fallback' | null>(null)
    const [feedback, setFeedback] = useState<{ error: boolean; text: string } | null>(null)
    const [testFeedback, setTestFeedback] = useState<{
        slot: 'primary' | 'fallback'
        error: boolean
        text: string
    } | null>(null)

    const primaryId = normalizedModelId(primary)
    const fallbackId = fallback ? normalizedModelId(fallback) : ''
    const primaryMaxTokens = parseMaxTokensInput(primaryMaxTokensInput)
    const fallbackMaxTokens = fallback
        ? parseMaxTokensInput(fallbackMaxTokensInput)
        : ({ valid: true, value: null } as const)
    const duplicate = fallback !== null && primary.provider === fallback.provider && primaryId !== '' && primaryId === fallbackId
    const canSave = primaryId !== ''
        && primaryMaxTokens.valid
        && (fallback === null || (fallbackId !== '' && fallbackMaxTokens.valid))
        && !duplicate
    const isBusy = saving || testingSlot !== null

    function resolveModelLimit(model: Model) {
        const limits = settings.providers.find((provider) => provider.provider_id === model.provider)?.model_max_parallel_runs ?? {}
        const modelId = normalizedModelId(model)
        const modelSpecific = Object.hasOwn(limits, modelId) ? limits[modelId] : null
        const configured = modelSpecific ?? settings.max_concurrent_tasks
        return {
            effective: Math.min(configured, role.max_parallel_runs, settings.max_concurrent_tasks),
            modelSpecific,
        }
    }

    async function test(slot: 'primary' | 'fallback', model: Model, parsedMaxTokens: ParsedMaxTokens) {
        const modelId = normalizedModelId(model)
        if (!modelId || !parsedMaxTokens.valid || isBusy) return
        setTestingSlot(slot)
        onSaving(true)
        setTestFeedback(null)
        try {
            const payload = parsedMaxTokens.value !== null
                ? { model_id: modelId, max_tokens: parsedMaxTokens.value }
                : { model_id: modelId }
            const response = await fetch(`${settingsPath}/${encodeURIComponent(model.provider)}/test`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-Office-Action': `${model.provider}-model-test` },
                body: JSON.stringify(payload),
            })
            if (!response.ok) throw await requestError(response, '모델 ID를 확인해 주세요.')
            const tokenNote = parsedMaxTokens.value !== null
                ? ` · max_tokens ${parsedMaxTokens.value.toLocaleString()}`
                : ''
            setTestFeedback({
                slot,
                error: false,
                text: `${slot === 'primary' ? '주 모델' : '예비 모델'} (${modelId}${tokenNote}) · 텍스트 응답 정상 확인`,
            })
        } catch (error) {
            setTestFeedback({
                slot,
                error: true,
                text: error instanceof Error ? error.message : '모델 응답 확인 실패',
            })
        } finally {
            setTestingSlot(null)
            onSaving(false)
        }
    }

    async function save() {
        if (!canSave || isBusy || !primaryMaxTokens.valid || !fallbackMaxTokens.valid) return
        setSaving(true)
        onSaving(true)
        setFeedback(null)
        const models: Models = {
            primary: {
                provider: primary.provider,
                model_id: primaryId,
                max_tokens: primaryMaxTokens.value,
            },
            fallback: fallback && {
                provider: fallback.provider,
                model_id: fallbackId,
                max_tokens: fallbackMaxTokens.value,
            },
        }
        try {
            const response = await fetch(`${settingsPath}/roles/${encodeURIComponent(role.role_id)}`, {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json', 'X-Office-Action': 'role-models-update' },
                body: JSON.stringify(models),
            })
            if (!response.ok) throw await requestError(response, '모델 ID를 확인해 주세요.')
            setPrimary(models.primary)
            setFallback(models.fallback)
            setPrimaryMaxTokensInput(formatMaxTokensDraft(models.primary.max_tokens))
            setFallbackMaxTokensInput(formatMaxTokensDraft(models.fallback?.max_tokens))
            onSaved(models)
            setFeedback({ error: false, text: `${role.label} 모델 설정을 저장했습니다. 다음 작업부터 적용됩니다.` })
        } catch (error) {
            setFeedback({ error: true, text: error instanceof Error ? error.message : '모델 설정 저장 실패' })
        } finally {
            setSaving(false)
            onSaving(false)
        }
    }

    const primaryLimit = primaryId ? resolveModelLimit(primary) : null
    const fallbackLimit = fallback && fallbackId ? resolveModelLimit(fallback) : null

    return (
        <form
            className="role-model-form"
            onSubmit={(event) => {
                event.preventDefault()
                void save()
            }}
        >
            <fieldset className="role-model-fieldset" disabled={isBusy}>
                <div className="model-pair-grid">
                    <ModelFields
                        slot="primary"
                        label="주 모델"
                        model={primary}
                        maxTokensInput={primaryMaxTokensInput}
                        parsedMaxTokens={primaryMaxTokens}
                        providers={settings.providers}
                        catalogIds={catalogs[primary.provider] ?? []}
                        isLoadingCatalog={loadingCatalogs.has(primary.provider)}
                        onRefreshCatalog={onRefreshCatalog}
                        isTesting={testingSlot === 'primary'}
                        onChange={(nextModel, resetMaxTokens) => {
                            if (!nextModel) return
                            setPrimary(nextModel)
                            if (resetMaxTokens) setPrimaryMaxTokensInput('')
                        }}
                        onMaxTokensInputChange={setPrimaryMaxTokensInput}
                        onTest={(model) => test('primary', model, primaryMaxTokens)}
                    />
                    <ModelFields
                        slot="fallback"
                        label="예비 모델"
                        model={fallback}
                        maxTokensInput={fallbackMaxTokensInput}
                        parsedMaxTokens={fallbackMaxTokens}
                        providers={settings.providers}
                        catalogIds={fallback ? (catalogs[fallback.provider] ?? []) : []}
                        isLoadingCatalog={fallback ? loadingCatalogs.has(fallback.provider) : false}
                        onRefreshCatalog={onRefreshCatalog}
                        optional
                        isTesting={testingSlot === 'fallback'}
                        onChange={(nextModel, resetMaxTokens) => {
                            setFallback(nextModel)
                            if (!nextModel || resetMaxTokens) setFallbackMaxTokensInput('')
                        }}
                        onMaxTokensInputChange={setFallbackMaxTokensInput}
                        onTest={(model) => test('fallback', model, fallbackMaxTokens)}
                    />
                </div>

                {testingSlot && (
                    <AlertBanner tone="info" compact>
                        {testingSlot === 'primary' ? '주 모델' : '예비 모델'}의 텍스트 응답을 확인하는 중입니다…
                    </AlertBanner>
                )}

                {testFeedback && (
                    <AlertBanner
                        tone={testFeedback.error ? 'danger' : 'success'}
                        title={testFeedback.slot === 'primary' ? '주 모델 테스트 결과' : '예비 모델 테스트 결과'}
                        compact
                    >
                        {testFeedback.text}
                    </AlertBanner>
                )}

                <section className="concurrency-summary-card" aria-label="동시 실행 한도 요약">
                    <div className="concurrency-summary-header">
                        <h3 className="concurrency-summary-title">{role.label} 적용 동시 실행 한도</h3>
                        <Badge roleId={role.role_id}>{role.label}</Badge>
                    </div>

                    <dl className="concurrency-metrics-grid">
                        <div className="concurrency-metric">
                            <dt>오피스 전역 한도</dt>
                            <dd>{settings.max_concurrent_tasks}건</dd>
                            <span className="concurrency-metric-sub">전체 동시 작업 상한</span>
                        </div>
                        <div className="concurrency-metric">
                            <dt>{role.label} 역할 한도</dt>
                            <dd>{role.max_parallel_runs}건</dd>
                            <span className="concurrency-metric-sub">해당 역할 동시 실행 상한</span>
                        </div>
                        <div className="concurrency-metric concurrency-metric--applied">
                            <dt>주 모델 실제 적용</dt>
                            <dd>{primaryLimit ? `${primaryLimit.effective}건` : '-'}</dd>
                            <span className="concurrency-metric-sub">
                                {primaryLimit?.modelSpecific !== null && primaryLimit?.modelSpecific !== undefined
                                    ? `모델별 상한 ${primaryLimit.modelSpecific}건 반영`
                                    : '전역 · 역할 기준 적용'}
                            </span>
                        </div>
                        <div className="concurrency-metric concurrency-metric--applied">
                            <dt>예비 모델 실제 적용</dt>
                            <dd>{fallbackLimit ? `${fallbackLimit.effective}건` : '미사용'}</dd>
                            <span className="concurrency-metric-sub">
                                {fallbackLimit
                                    ? (fallbackLimit.modelSpecific !== null
                                        ? `모델별 상한 ${fallbackLimit.modelSpecific}건 반영`
                                        : '전역 · 역할 기준 적용')
                                    : '주 모델 실패 시 자동 전환 안 함'}
                            </span>
                        </div>
                    </dl>

                    <p className="concurrency-footnote">
                        실제 동시 실행 수는 전역 · 역할 · 모델별 한도 중 가장 작은 값으로 제한됩니다. 계정별 분당 요청·토큰 한도는 해당 공급자 콘솔에서 확인해 주세요.
                    </p>
                </section>

                {duplicate && (
                    <AlertBanner tone="danger" compact>
                        주 모델과 예비 모델을 서로 다르게 설정해 주세요.
                    </AlertBanner>
                )}

                <div className="role-model-save-bar">
                    <p className="role-model-save-note">
                        변경 사항은 저장 후 새로 시작되는 작업부터 적용됩니다.
                    </p>
                    <Button
                        type="submit"
                        variant="primary"
                        disabled={!canSave || testingSlot !== null}
                        isLoading={saving}
                    >
                        {saving ? '저장 중…' : `${role.label} 모델 설정 저장`}
                    </Button>
                </div>
            </fieldset>

            {feedback && (
                <AlertBanner tone={feedback.error ? 'danger' : 'success'} compact>
                    {feedback.text}
                </AlertBanner>
            )}
        </form>
    )
}


function ModelFields({
    slot,
    label,
    model,
    maxTokensInput,
    parsedMaxTokens,
    providers,
    catalogIds,
    isLoadingCatalog,
    onRefreshCatalog,
    optional = false,
    isTesting,
    onChange,
    onMaxTokensInputChange,
    onTest,
}: {
    slot: 'primary' | 'fallback'
    label: string
    model: Model | null
    maxTokensInput: string
    parsedMaxTokens: ParsedMaxTokens
    providers: Provider[]
    catalogIds: string[]
    isLoadingCatalog: boolean
    onRefreshCatalog: (provider: Provider) => void
    optional?: boolean
    isTesting: boolean
    onChange: (model: Model | null, resetMaxTokens?: boolean) => void
    onMaxTokensInputChange: (value: string) => void
    onTest: (model: Model) => Promise<void>
}) {
    const providerId = useId()
    const catalogSelectId = useId()
    const catalogFilterId = useId()
    const modelInputId = useId()
    const maxTokensInputId = useId()
    const maxTokensHintId = useId()
    const modelInputRef = useRef<HTMLInputElement>(null)
    const [filterQuery, setFilterQuery] = useState('')
    const provider = providers.find((entry) => entry.provider_id === model?.provider)

    const trimmedQuery = filterQuery.trim().toLowerCase()
    const filteredCatalogIds = trimmedQuery
        ? catalogIds.filter((id) => id.toLowerCase().includes(trimmedQuery))
        : catalogIds

    const currentModelId = model ? normalizedModelId(model) : ''
    const isInFilteredCatalog = Boolean(currentModelId && filteredCatalogIds.includes(currentModelId))
    const isInFullCatalog = Boolean(currentModelId && catalogIds.includes(currentModelId))

    return (
        <div className={`model-slot-card${slot === 'primary' ? ' model-slot-card--primary' : ''}`}>
            <header className="model-slot-header">
                <h3 className="model-slot-title">{label}</h3>
                <Badge tone={slot === 'primary' ? 'brand' : 'neutral'}>
                    {slot === 'primary' ? '필수 · 기본 호출' : '선택 · 실패 시 전환'}
                </Badge>
            </header>

            <div className="model-slot-fields">
                <div className="settings-field">
                    <label htmlFor={providerId}>공급자</label>
                    <select
                        id={providerId}
                        value={model?.provider ?? ''}
                        onChange={(event) => {
                            const id = event.target.value
                            setFilterQuery('')
                            onChange(id ? { provider: id, model_id: '', max_tokens: null } : null, true)
                        }}
                    >
                        {optional && <option value="">사용 안 함</option>}
                        {providers.map((entry) => (
                            <option key={entry.provider_id} value={entry.provider_id}>
                                {entry.label}{entry.key_configured ? '' : ' (키 미설정)'}
                            </option>
                        ))}
                    </select>
                </div>

                {model ? (
                    <>
                        <div className="settings-field">
                            <div className="settings-field-label-row">
                                <label htmlFor={catalogSelectId}>후보 모델 선택</label>
                                <span className="settings-field-meta">
                                    {catalogIds.length > 0 && (
                                        <span>
                                            {trimmedQuery
                                                ? `검색 ${filteredCatalogIds.length} / ${catalogIds.length}개`
                                                : `전체 ${catalogIds.length}개`}
                                        </span>
                                    )}
                                    {provider?.key_configured && (
                                        <Button
                                            variant="ghost"
                                            size="sm"
                                            disabled={isLoadingCatalog}
                                            isLoading={isLoadingCatalog}
                                            onClick={() => onRefreshCatalog(provider)}
                                        >
                                            {isLoadingCatalog ? '불러오는 중…' : (catalogIds.length > 0 ? '목록 새로고침' : '목록 불러오기')}
                                        </Button>
                                    )}
                                </span>
                            </div>

                            {catalogIds.length > 0 ? (
                                <div className="model-catalog-picker">
                                    {catalogIds.length > 12 && (
                                        <input
                                            id={catalogFilterId}
                                            className="model-catalog-search"
                                            type="search"
                                            aria-label={`${label} 후보 검색`}
                                            placeholder="모델 이름 필터 (예: kimi, nemotron, gpt, gemini)"
                                            value={filterQuery}
                                            onChange={(event) => setFilterQuery(event.target.value)}
                                        />
                                    )}
                                    <select
                                        id={catalogSelectId}
                                        value={isInFilteredCatalog ? currentModelId : CUSTOM_MODEL_OPTION}
                                        onChange={(event) => {
                                            const nextValue = event.target.value
                                            if (nextValue === CUSTOM_MODEL_OPTION) {
                                                modelInputRef.current?.focus()
                                                return
                                            }
                                            onChange({ ...model, model_id: nextValue })
                                        }}
                                    >
                                        <option value={CUSTOM_MODEL_OPTION}>
                                            {currentModelId
                                                ? (isInFullCatalog
                                                    ? '다른 모델 선택 또는 아래에서 직접 입력'
                                                    : `직접 입력 사용 (${currentModelId})`)
                                                : '목록에서 모델을 선택해 주세요'}
                                        </option>
                                        {filteredCatalogIds.map((id) => (
                                            <option key={id} value={id}>{id}</option>
                                        ))}
                                    </select>
                                </div>
                            ) : (
                                <p className="settings-field-hint">
                                    {isLoadingCatalog
                                        ? `${provider?.label ?? '공급자'} 모델 목록을 자동으로 불러오는 중입니다…`
                                        : provider?.key_configured
                                            ? '조회된 후보가 없습니다. 목록 불러오기를 누르거나 아래에 모델 ID를 직접 입력해 주세요.'
                                            : '상단에서 API 키를 등록하면 공급자 모델 목록을 바로 선택할 수 있습니다. (직접 입력 가능)'}
                                </p>
                            )}
                        </div>

                        <div className="settings-field">
                            <label htmlFor={modelInputId}>{label} ID (직접 입력 가능)</label>
                            <input
                                ref={modelInputRef}
                                id={modelInputId}
                                value={model.model_id}
                                placeholder="예: moonshotai/kimi-k3.1-pro"
                                onChange={(event) => onChange({ ...model, model_id: event.target.value })}
                                required
                                maxLength={200}
                            />
                            {catalogIds.length > 0 && currentModelId && !isInFullCatalog && (
                                <p className="settings-field-hint">
                                    카탈로그 목록에 없는 최신·프리뷰 모델 ID를 직접 입력 중입니다. 그대로 테스트 및 저장할 수 있습니다.
                                </p>
                            )}
                        </div>

                        <div className="settings-field">
                            <div className="settings-field-label-row">
                                <label htmlFor={maxTokensInputId}>최대 출력 토큰 (max_tokens · 선택)</label>
                                <Badge tone={parsedMaxTokens.valid && parsedMaxTokens.value !== null ? 'creative' : 'neutral'} mono>
                                    {parsedMaxTokens.valid && parsedMaxTokens.value !== null
                                        ? `${parsedMaxTokens.value.toLocaleString()} tok`
                                        : '기본값 자동'}
                                </Badge>
                            </div>

                            <div className="model-max-tokens-presets" role="group" aria-label={`${label} max_tokens 빠른 프리셋`}>
                                {MAX_TOKENS_PRESETS.map((preset) => {
                                    const pressed = parsedMaxTokens.valid && parsedMaxTokens.value === preset.value
                                    return (
                                        <button
                                            key={preset.label}
                                            type="button"
                                            className="model-preset-chip"
                                            aria-pressed={pressed}
                                            onClick={() => onMaxTokensInputChange(preset.value === null ? '' : String(preset.value))}
                                        >
                                            {preset.label}
                                        </button>
                                    )
                                })}
                            </div>

                            <input
                                id={maxTokensInputId}
                                type="number"
                                min={MIN_MODEL_MAX_TOKENS}
                                max={MAX_MODEL_MAX_TOKENS}
                                step={1}
                                placeholder="비워 두면 기본값(일반 4096 · EXAONE 8192) 적용"
                                value={maxTokensInput}
                                aria-invalid={!parsedMaxTokens.valid || undefined}
                                aria-describedby={maxTokensHintId}
                                onChange={(event) => onMaxTokensInputChange(event.target.value)}
                            />

                            {!parsedMaxTokens.valid ? (
                                <p id={maxTokensHintId} className="settings-field-error" role="alert">
                                    {parsedMaxTokens.message}
                                </p>
                            ) : (
                                <p id={maxTokensHintId} className="settings-field-hint">
                                    추론 모델(예: kimi-k3.1-pro, EXAONE)은 추론 토큰과 최종 답변이 max_tokens를 함께 사용하므로 8,192~16,384 이상 지정을 권장합니다.
                                </p>
                            )}
                        </div>
                    </>
                ) : (
                    <p className="model-slot-empty">
                        예비 모델을 사용하지 않도록 설정되어 있습니다. 필요할 때 공급자를 선택해 Fallback 모델을 지정할 수 있습니다.
                    </p>
                )}
            </div>

            {model && (
                <div className="model-slot-footer">
                    <span className="model-slot-key-hint">
                        {provider && !provider.key_configured ? `${provider.label} API 키가 미설정 상태입니다.` : ''}
                    </span>
                    <Button
                        variant="secondary"
                        size="sm"
                        disabled={!provider?.key_configured || !normalizedModelId(model) || !parsedMaxTokens.valid}
                        isLoading={isTesting}
                        onClick={() => void onTest(model)}
                    >
                        {isTesting ? '응답 확인 중…' : `${label} 테스트`}
                    </Button>
                </div>
            )}
        </div>
    )
}
