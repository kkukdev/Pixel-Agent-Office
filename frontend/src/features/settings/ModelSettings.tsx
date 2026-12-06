import { useEffect, useState } from 'react'


const settingsPath = '/api/model-settings'

type Model = { provider: string; model_id: string }
type Models = { primary: Model; fallback: Model | null }
type RoleSettings = { role_id: string; label: string; max_parallel_runs: number; models: Models }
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

async function requestError(response: Response, fallback: string) {
    const payload = await response.json().catch(() => null)
    return new Error(typeof payload?.detail === 'string' ? payload.detail : fallback)
}

function normalizedModelId(model: Model) {
    const id = model.model_id.trim()
    return model.provider === 'gemini' ? id.replace(/^models\//, '') : id
}

export function ModelSettings() {
    const [settings, setSettings] = useState<Settings | null>(null)
    const [roleId, setRoleId] = useState('')
    const [loadError, setLoadError] = useState('')
    const [catalogs, setCatalogs] = useState<Record<string, string[]>>({})
    const [catalogStatus, setCatalogStatus] = useState('')
    const [loadingCatalog, setLoadingCatalog] = useState<string | null>(null)
    const [savingKey, setSavingKey] = useState(false)
    const [saving, setSaving] = useState(false)

    useEffect(() => {
        const controller = new AbortController()
        async function load() {
            try {
                const response = await fetch(settingsPath, { cache: 'no-store', signal: controller.signal })
                if (!response.ok) throw await requestError(response, '모델 설정을 불러오지 못했습니다.')
                const data: Settings = await response.json()
                if (controller.signal.aborted) return
                setSettings(data)
                setRoleId(data.roles[0]?.role_id ?? '')
            } catch (error) {
                if (!controller.signal.aborted) setLoadError(error instanceof Error ? error.message : '모델 설정 조회 실패')
            }
        }
        void load()
        return () => controller.abort()
    }, [])

    async function loadCatalog(provider: Provider) {
        setLoadingCatalog(provider.provider_id)
        setCatalogStatus('')
        try {
            const response = await fetch(`${settingsPath}/${encodeURIComponent(provider.provider_id)}/models`, { cache: 'no-store' })
            if (!response.ok) throw await requestError(response, '모델 목록을 불러오지 못했습니다.')
            const ids: string[] = await response.json()
            setCatalogs((current) => ({ ...current, [provider.provider_id]: ids }))
            setCatalogStatus(ids.length ? `${provider.label} 모델 후보 ${ids.length}개를 불러왔습니다.` : '조회된 모델이 없습니다.')
        } catch (error) {
            setCatalogStatus(error instanceof Error ? error.message : '모델 목록 조회 실패')
        } finally {
            setLoadingCatalog(null)
        }
    }

    function updateKeyStatus(providerId: string, configured: boolean) {
        setSettings((current) => current && ({
            ...current,
            providers: current.providers.map((provider) => provider.provider_id === providerId
                ? { ...provider, key_configured: configured }
                : provider),
        }))
        setCatalogs((current) => ({ ...current, [providerId]: [] }))
        setCatalogStatus('')
    }

    const role = settings?.roles.find((entry) => entry.role_id === roleId)

    return (
        <section className="office-panel model-settings" aria-labelledby="model-settings-title">
            <h2 id="model-settings-title">공급자와 역할별 모델 설정</h2>
            {loadError && <p role="alert">{loadError}</p>}
            {!settings && !loadError && <p role="status">모델 설정을 불러오는 중입니다.</p>}
            {settings && (
                <>
                    {settings.providers.map((provider) => (
                        <fieldset key={provider.provider_id}>
                            <legend>{provider.label}</legend>
                            <ProviderKeyForm provider={provider} disabled={loadingCatalog !== null || savingKey}
                                onSaving={setSavingKey} onSaved={(configured) => updateKeyStatus(provider.provider_id, configured)} />
                            <div>
                                <button type="button" disabled={!provider.key_configured || loadingCatalog !== null || savingKey}
                                    onClick={() => void loadCatalog(provider)}>
                                    {loadingCatalog === provider.provider_id ? '목록 조회 중…' : `${provider.label} 모델 목록 조회`}
                                </button>
                            </div>
                            <datalist id={`model-catalog-${provider.provider_id}`}>
                                {(catalogs[provider.provider_id] ?? []).map((id) => <option key={id} value={id} />)}
                            </datalist>
                        </fieldset>
                    ))}
                    {catalogStatus && <p role="status">{catalogStatus} 모델 ID는 직접 입력할 수 있어요.</p>}
                    <label>
                        역할
                        <select value={roleId} disabled={saving} onChange={(event) => setRoleId(event.target.value)}>
                            {settings.roles.map((entry) => <option key={entry.role_id} value={entry.role_id}>{entry.label}</option>)}
                        </select>
                    </label>
                    {role && (
                        <RoleModelForm key={role.role_id} role={role} settings={settings} onSaving={setSaving}
                            onSaved={(models) => setSettings((current) => current && ({
                                ...current,
                                roles: current.roles.map((entry) => entry.role_id === role.role_id ? { ...entry, models } : entry),
                            }))}
                        />
                    )}
                </>
            )}
        </section>
    )
}

function ProviderKeyForm({ provider, disabled, onSaving, onSaved }: {
    provider: Provider
    disabled: boolean
    onSaving: (saving: boolean) => void
    onSaved: (configured: boolean) => void
}) {
    const [apiKey, setApiKey] = useState('')
    const [pending, setPending] = useState<'PUT' | 'DELETE' | null>(null)
    const [feedback, setFeedback] = useState<{ error: boolean; text: string } | null>(null)

    async function changeKey(method: 'PUT' | 'DELETE') {
        const key = apiKey.trim()
        if (disabled || pending || (method === 'PUT' && !key)) return
        if (method === 'DELETE' && !window.confirm(`${provider.label} API 키를 삭제할까요?`)) return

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
            onSaved(method === 'PUT')
            setFeedback({
                error: false,
                text: method === 'PUT' ? '키를 검증하고 저장했습니다. 새 요청부터 적용됩니다.' : 'API 키를 삭제했습니다.',
            })
        } catch (error) {
            setFeedback({ error: true, text: error instanceof Error ? error.message : 'API 키 변경 실패' })
        } finally {
            setPending(null)
            onSaving(false)
        }
    }

    return (
        <form onSubmit={(event) => { event.preventDefault(); void changeKey('PUT') }}>
            <p>{provider.key_configured ? 'API 키 설정됨' : 'API 키 미설정'}</p>
            <label>
                새 {provider.label} API 키
                <input type="password" autoComplete="new-password" spellCheck={false} maxLength={2048}
                    value={apiKey} disabled={disabled} onChange={(event) => setApiKey(event.target.value)} />
            </label>
            <div className="model-test-actions">
                <button type="submit" disabled={disabled || !apiKey.trim()}>
                    {pending === 'PUT' ? '키 검증 중…' : '키 검증 후 저장'}
                </button>
                <button type="button" disabled={disabled || !provider.key_configured} onClick={() => void changeKey('DELETE')}>
                    {pending === 'DELETE' ? '삭제 중…' : '키 삭제'}
                </button>
            </div>
            {feedback && <p role={feedback.error ? 'alert' : 'status'}>{feedback.text}</p>}
        </form>
    )
}

function RoleModelForm({ role, settings, onSaving, onSaved }: {
    role: RoleSettings
    settings: Settings
    onSaving: (saving: boolean) => void
    onSaved: (models: Models) => void
}) {
    const [primary, setPrimary] = useState(role.models.primary)
    const [fallback, setFallback] = useState(role.models.fallback)
    const [saving, setSaving] = useState(false)
    const [testing, setTesting] = useState(false)
    const [feedback, setFeedback] = useState<{ error: boolean; text: string } | null>(null)
    const [testFeedback, setTestFeedback] = useState<{ error: boolean; text: string } | null>(null)
    const primaryId = normalizedModelId(primary)
    const fallbackId = fallback ? normalizedModelId(fallback) : ''
    const duplicate = fallback !== null && primary.provider === fallback.provider && primaryId !== '' && primaryId === fallbackId
    const canSave = primaryId !== '' && (fallback === null || fallbackId !== '') && !duplicate

    function modelLimit(model: Model) {
        const limits = settings.providers.find((provider) => provider.provider_id === model.provider)?.model_max_parallel_runs ?? {}
        const modelId = normalizedModelId(model)
        const configured = Object.hasOwn(limits, modelId)
            ? limits[modelId]
            : settings.max_concurrent_tasks
        return Math.min(configured, role.max_parallel_runs, settings.max_concurrent_tasks)
    }

    async function test(model: Model) {
        const modelId = normalizedModelId(model)
        if (!modelId || saving || testing) return
        setTesting(true)
        onSaving(true)
        setTestFeedback(null)
        try {
            const response = await fetch(`${settingsPath}/${encodeURIComponent(model.provider)}/test`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-Office-Action': `${model.provider}-model-test` },
                body: JSON.stringify({ model_id: modelId }),
            })
            if (!response.ok) throw await requestError(response, '모델 ID를 확인해 주세요.')
            setTestFeedback({ error: false, text: `${modelId} · 텍스트 응답 확인` })
        } catch (error) {
            setTestFeedback({ error: true, text: error instanceof Error ? error.message : '모델 응답 확인 실패' })
        } finally {
            setTesting(false)
            onSaving(false)
        }
    }

    async function save() {
        if (!canSave || saving || testing) return
        setSaving(true)
        onSaving(true)
        setFeedback(null)
        const models: Models = {
            primary: { ...primary, model_id: primaryId },
            fallback: fallback && { ...fallback, model_id: fallbackId },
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
            onSaved(models)
            setFeedback({ error: false, text: '저장했습니다. 다음 작업부터 적용됩니다.' })
        } catch (error) {
            setFeedback({ error: true, text: error instanceof Error ? error.message : '모델 설정 저장 실패' })
        } finally {
            setSaving(false)
            onSaving(false)
        }
    }

    return (
        <form onSubmit={(event) => { event.preventDefault(); void save() }}>
            <fieldset disabled={saving || testing}>
                <legend>{role.label} 모델</legend>
                <ModelFields label="주 모델" model={primary} providers={settings.providers}
                    onChange={(model) => { if (model) setPrimary(model) }} onTest={test} />
                <ModelFields label="예비 모델" model={fallback} providers={settings.providers}
                    optional onChange={setFallback} onTest={test} />
                {testing && <p role="status">모델 응답을 확인하는 중입니다.</p>}
                {testFeedback && <p role={testFeedback.error ? 'alert' : 'status'}>{testFeedback.text}</p>}
                <p>
                    오피스 동시 실행 한도 · 전체 {settings.max_concurrent_tasks}건 · 역할 {role.max_parallel_runs}건
                    {primaryId && ` · 주 모델 적용 ${modelLimit(primary)}건`}
                    {fallback && fallbackId && ` · 예비 모델 적용 ${modelLimit(fallback)}건`}
                </p>
                <p>계정별 분당 요청·토큰 한도는 해당 공급자에서 확인해 주세요.</p>
                {duplicate && <p role="alert">주 모델과 예비 모델을 서로 다르게 설정해 주세요.</p>}
                <button type="submit" disabled={!canSave}>{saving ? '저장 중…' : '모델 설정 저장'}</button>
            </fieldset>
            {feedback && <p role={feedback.error ? 'alert' : 'status'}>{feedback.text}</p>}
        </form>
    )
}

function ModelFields({ label, model, providers, optional = false, onChange, onTest }: {
    label: string
    model: Model | null
    providers: Provider[]
    optional?: boolean
    onChange: (model: Model | null) => void
    onTest: (model: Model) => Promise<void>
}) {
    const provider = providers.find((entry) => entry.provider_id === model?.provider)

    return (
        <fieldset>
            <legend>{label}</legend>
            <label>
                공급자
                <select value={model?.provider ?? ''} onChange={(event) => {
                    const id = event.target.value
                    onChange(id ? { provider: id, model_id: '' } : null)
                }}>
                    {optional && <option value="">사용 안 함</option>}
                    {providers.map((entry) => <option key={entry.provider_id} value={entry.provider_id}>{entry.label}</option>)}
                </select>
            </label>
            {model && (
                <>
                    <label>
                        {label} ID
                        <input list={`model-catalog-${model.provider}`} value={model.model_id}
                            onChange={(event) => onChange({ ...model, model_id: event.target.value })} required maxLength={200} />
                    </label>
                    <button type="button" disabled={!provider?.key_configured || !normalizedModelId(model)}
                        onClick={() => void onTest(model)}>{label} 테스트</button>
                </>
            )}
        </fieldset>
    )
}
