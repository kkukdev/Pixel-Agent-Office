import { useEffect, useState } from 'react'


const settingsPath = '/api/model-settings'

type Model = { provider: 'nvidia'; model_id: string }
type Models = { primary: Model; fallback: Model | null }
type RoleSettings = { role_id: string; label: string; max_parallel_runs: number; models: Models }
type Settings = {
    nvidia_key_configured: boolean
    max_concurrent_tasks: number
    model_max_parallel_runs: Record<string, number>
    roles: RoleSettings[]
}

async function requestError(response: Response, fallback: string) {
    const payload = await response.json().catch(() => null)
    return new Error(typeof payload?.detail === 'string' ? payload.detail : fallback)
}

export function ModelSettings() {
    const [settings, setSettings] = useState<Settings | null>(null)
    const [roleId, setRoleId] = useState('')
    const [loadError, setLoadError] = useState('')
    const [catalog, setCatalog] = useState<string[]>([])
    const [catalogStatus, setCatalogStatus] = useState('')
    const [loadingCatalog, setLoadingCatalog] = useState(false)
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

    async function loadCatalog() {
        setLoadingCatalog(true)
        setCatalogStatus('')
        try {
            const response = await fetch(`${settingsPath}/nvidia/models`, { cache: 'no-store' })
            if (!response.ok) throw await requestError(response, '모델 목록을 불러오지 못했습니다.')
            const ids: string[] = await response.json()
            setCatalog(ids)
            setCatalogStatus(ids.length ? `등록 후보 ${ids.length}개를 불러왔습니다.` : '조회된 모델이 없습니다.')
        } catch (error) {
            setCatalogStatus(error instanceof Error ? error.message : '모델 목록 조회 실패')
        } finally {
            setLoadingCatalog(false)
        }
    }

    const role = settings?.roles.find((entry) => entry.role_id === roleId)

    return (
        <section className="office-panel model-settings" aria-labelledby="model-settings-title">
            <h2 id="model-settings-title">공급자와 역할별 모델 설정</h2>
            {loadError && <p role="alert">{loadError}</p>}
            {!settings && !loadError && <p role="status">모델 설정을 불러오는 중입니다.</p>}
            {settings && (
                <>
                    <p>NVIDIA Build · {settings.nvidia_key_configured ? 'API 키 설정됨' : 'API 키 미설정'}</p>
                    <button type="button" disabled={!settings.nvidia_key_configured || loadingCatalog} onClick={() => void loadCatalog()}>
                        {loadingCatalog ? '목록 조회 중…' : 'NVIDIA 모델 목록 조회'}
                    </button>
                    {catalogStatus && <p role="status">{catalogStatus} 모델 ID는 직접 입력할 수 있어요.</p>}
                    <datalist id="nvidia-model-catalog">
                        {catalog.map((id) => <option key={id} value={id} />)}
                    </datalist>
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

function RoleModelForm({ role, settings, onSaving, onSaved }: {
    role: RoleSettings
    settings: Settings
    onSaving: (saving: boolean) => void
    onSaved: (models: Models) => void
}) {
    const [primary, setPrimary] = useState(role.models.primary.model_id)
    const [fallback, setFallback] = useState(role.models.fallback?.model_id ?? '')
    const [saving, setSaving] = useState(false)
    const [testing, setTesting] = useState(false)
    const [feedback, setFeedback] = useState<{ error: boolean; text: string } | null>(null)
    const [testFeedback, setTestFeedback] = useState<{ error: boolean; text: string } | null>(null)
    const duplicate = fallback.trim() !== '' && primary.trim() === fallback.trim()

    function modelLimit(model: string) {
        const configured = Object.hasOwn(settings.model_max_parallel_runs, model.trim())
            ? settings.model_max_parallel_runs[model.trim()]
            : settings.max_concurrent_tasks
        return Math.min(configured, role.max_parallel_runs, settings.max_concurrent_tasks)
    }

    async function test(modelId: string) {
        if (!modelId.trim() || saving || testing) return
        setTesting(true)
        onSaving(true)
        setTestFeedback(null)
        try {
            const response = await fetch(`${settingsPath}/nvidia/test`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-Office-Action': 'nvidia-model-test' },
                body: JSON.stringify({ model_id: modelId.trim() }),
            })
            if (!response.ok) throw await requestError(response, '모델 ID를 확인해 주세요.')
            setTestFeedback({ error: false, text: `${modelId.trim()} · 텍스트 응답 확인` })
        } catch (error) {
            setTestFeedback({ error: true, text: error instanceof Error ? error.message : '모델 응답 확인 실패' })
        } finally {
            setTesting(false)
            onSaving(false)
        }
    }

    async function save() {
        if (!primary.trim() || duplicate || saving || testing) return
        setSaving(true)
        onSaving(true)
        setFeedback(null)
        const models: Models = {
            primary: { provider: 'nvidia', model_id: primary.trim() },
            fallback: fallback.trim() ? { provider: 'nvidia', model_id: fallback.trim() } : null,
        }
        try {
            const response = await fetch(`${settingsPath}/roles/${encodeURIComponent(role.role_id)}`, {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json', 'X-Office-Action': 'role-models-update' },
                body: JSON.stringify(models),
            })
            if (!response.ok) throw await requestError(response, '모델 ID를 확인해 주세요.')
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
                <label>
                    주 모델 ID
                    <input list="nvidia-model-catalog" value={primary} onChange={(event) => setPrimary(event.target.value)}
                        required maxLength={200} />
                </label>
                <label>
                    예비 모델 ID
                    <input list="nvidia-model-catalog" value={fallback} onChange={(event) => setFallback(event.target.value)}
                        maxLength={200} placeholder="선택 사항" />
                </label>
                <div className="model-test-actions">
                    <button type="button" disabled={!settings.nvidia_key_configured || !primary.trim()}
                        onClick={() => void test(primary)}>주 모델 테스트</button>
                    <button type="button" disabled={!settings.nvidia_key_configured || !fallback.trim()}
                        onClick={() => void test(fallback)}>예비 모델 테스트</button>
                </div>
                {testing && <p role="status">모델 응답을 확인하는 중입니다.</p>}
                {testFeedback && <p role={testFeedback.error ? 'alert' : 'status'}>{testFeedback.text}</p>}
                <p>
                    오피스 동시 실행 한도 · 전체 {settings.max_concurrent_tasks}건 · 역할 {role.max_parallel_runs}건
                    {primary.trim() && ` · 주 모델 적용 ${modelLimit(primary)}건`}
                    {fallback.trim() && ` · 예비 모델 적용 ${modelLimit(fallback)}건`}
                </p>
                <p>계정별 분당 요청·토큰 한도는 NVIDIA에서 확인해 주세요.</p>
                {duplicate && <p role="alert">주 모델과 예비 모델을 서로 다르게 설정해 주세요.</p>}
                <button type="submit" disabled={!primary.trim() || duplicate}>{saving ? '저장 중…' : '모델 설정 저장'}</button>
            </fieldset>
            {feedback && <p role={feedback.error ? 'alert' : 'status'}>{feedback.text}</p>}
        </form>
    )
}
