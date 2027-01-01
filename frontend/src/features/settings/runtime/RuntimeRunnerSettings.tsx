import { useEffect, useId, useState } from 'react'

import { getErrorMessage } from '../../../shared/api/apiClient'
import { AlertBanner, Badge, Button, ConfirmDialog, Panel } from '../../../shared/ui'
import type { RunModelSettingsRequest } from '../model/useModelSettingsRequest'
import { AntigravityAccountControls } from './AntigravityAccountControls'
import { CodexAccountControls } from './CodexAccountControls'
import { readRunnerSettings, runnerStates, saveRunnerBinding, type RunnerSettings } from './runnerSettingsApi'
import { runtimeLabels } from './runtimeApi'


interface RunnerSettingsProps {
    saving: boolean
    runRequest: RunModelSettingsRequest
    onAccountGuideOpened: () => void
    onChanged: () => void
}

interface RunnerBindingFormProps {
    settings: RunnerSettings
    saving: boolean
    onSave: (settings: RunnerSettings, runnerId: string | null) => Promise<void>
    onAccountGuideOpened: () => void
    onAccountChecked: () => void
}

/** 한 공급자의 허용 실행기 선택과 등록·변경·해제 입력 */
function RunnerBindingForm({ settings, saving, onSave, onAccountGuideOpened, onAccountChecked }: RunnerBindingFormProps) {
    const pickerId = useId()
    const [draft, setDraft] = useState(settings.runner_id ?? '')
    const [confirmOpen, setConfirmOpen] = useState(false)
    const label = runtimeLabels[settings.runtime]
    const hasCurrentChoice = settings.runner_id !== null && settings.candidates.includes(settings.runner_id)
    const canSave = !saving && settings.candidates.includes(draft) && draft !== settings.runner_id
    const canDisconnect = settings.runner_id !== null && settings.runner_id !== 'legacy'

    return (
        <li>
            <strong>{label}</strong>
            {(!hasCurrentChoice || (settings.runtime === 'codex_cli' && settings.status === 'connection_error')) && (
                <div><Badge tone={settings.status === 'connection_error' ? 'warning' : 'neutral'}>{runnerStates[settings.status]}</Badge></div>
            )}
            {settings.candidates.length === 0 && <p>운영자가 지정한 실행기가 없습니다.</p>}
            <div className="runtime-profile-actions runtime-runner-actions">
                <div className="settings-field runtime-runner-field">
                    <label htmlFor={pickerId}>{label} 실행기</label>
                    <select id={pickerId} value={draft} onChange={(event) => setDraft(event.target.value)} disabled={saving || !settings.candidates.length}>
                        <option value="" disabled>실행기 선택</option>
                        {settings.runner_id && !hasCurrentChoice && (
                            <option value={settings.runner_id} disabled>
                                {settings.runner_id === 'legacy' ? '기존 단일 실행기' : settings.runner_id + ' · 사용 불가'}
                            </option>
                        )}
                        {settings.candidates.map((id) => <option key={id} value={id}>{id}</option>)}
                    </select>
                </div>
                <Button size="sm" variant="primary" disabled={!canSave} onClick={() => { void onSave(settings, draft) }}>
                    {settings.runner_id === null ? '등록' : '변경'}
                </Button>
                {canDisconnect && (
                    <Button size="sm" variant="secondary" disabled={saving} onClick={() => setConfirmOpen(true)}>등록 해제</Button>
                )}
            </div>
            {hasCurrentChoice && settings.runner_id && (
                settings.runtime === 'codex_cli'
                    ? <CodexAccountControls key={settings.runner_id} runnerId={settings.runner_id} saving={saving} onAccountChanged={onAccountChecked} />
                    : <AntigravityAccountControls key={settings.runner_id} runnerId={settings.runner_id} initialStatus={settings.status}
                        saving={saving} onAccountGuideOpened={onAccountGuideOpened} onAccountChecked={onAccountChecked} />
            )}
            <ConfirmDialog
                open={confirmOpen}
                title={label + ' 실행기 등록 해제'}
                description="새 작업은 이 실행기를 사용할 수 없습니다. 실행기의 계정 로그인은 별도로 관리합니다."
                confirmLabel="등록 해제"
                isPending={saving}
                onConfirm={() => { setConfirmOpen(false); void onSave(settings, null) }}
                onCancel={() => setConfirmOpen(false)}
            />
        </li>
    )
}

/** 공급자별 실행기 등록 상태 갱신과 다른 런타임 설정 쓰기의 동시 요청 방지 */
export function RuntimeRunnerSettings({ saving, runRequest, onAccountGuideOpened, onChanged }: RunnerSettingsProps) {
    const [revision, setRevision] = useState(0)
    const [response, setResponse] = useState<{ revision: number; data: RunnerSettings[] } | { revision: number; error: string } | null>(null)
    const [feedback, setFeedback] = useState<{ error: boolean; message: string } | null>(null)
    const current = response?.revision === revision ? response : null

    useEffect(() => {
        const controller = new AbortController()
        void readRunnerSettings(controller.signal).then((data) => {
            if (!controller.signal.aborted) setResponse({ revision, data })
        }).catch((error: unknown) => {
            if (!controller.signal.aborted) setResponse({ revision, error: getErrorMessage(error, '실행기 설정을 불러오지 못했습니다.') })
        })
        return () => controller.abort()
    }, [revision])

    /** 저장 시점의 연결을 검증하고 실행기·프로필 준비 상태를 다시 조회 */
    async function save(settings: RunnerSettings, runnerId: string | null) {
        await runRequest(async (signal) => {
            setFeedback(null)
            try {
                await saveRunnerBinding(settings.runtime, runnerId, settings.runner_id, signal)
                if (signal.aborted) return
                setFeedback({ error: false, message: runnerId === null ? '실행기 등록을 해제했습니다.' : '실행기 등록을 저장했습니다.' })
                setRevision((value) => value + 1)
                onChanged()
            } catch (error) {
                if (!signal.aborted) setFeedback({ error: true, message: getErrorMessage(error, '실행기 등록 설정을 저장하지 못했습니다.') })
            }
        })
    }

    return (
        <Panel
            className="runtime-runner-settings"
            title="구독 실행기"
            subtitle="이 설치에서 운영자가 지정한 실행기를 선택하고 계정을 연결합니다."
            actions={<Button size="sm" onClick={() => {
                setRevision((value) => value + 1)
                onChanged()
            }} disabled={!current || saving}>연결 상태 새로고침</Button>}
        >
            {!current && <p role="status">실행기 연결을 확인하는 중입니다.</p>}
            {current && 'error' in current && <AlertBanner tone="danger">{current.error}</AlertBanner>}
            {current && 'data' in current && (
                <ul className="runtime-profile-list">
                    {current.data.map((settings) => <RunnerBindingForm key={settings.runtime} settings={settings} saving={saving} onSave={save}
                        onAccountGuideOpened={onAccountGuideOpened} onAccountChecked={onChanged} />)}
                </ul>
            )}
            {feedback && <AlertBanner tone={feedback.error ? 'danger' : 'success'} compact>{feedback.message}</AlertBanner>}
        </Panel>
    )
}
