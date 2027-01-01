import { useEffect, useId, useRef, useState } from 'react'

import { getErrorMessage } from '../../../shared/api/apiClient'
import { AlertBanner, Badge, Button } from '../../../shared/ui'
import { antigravityLoginLabels, requestAntigravityLogin, type AntigravityLoginAction, type AntigravityLoginState } from './antigravityAccountApi'
import { readAntigravityAccountStatus, runnerStates, type RunnerSettings } from './runnerSettingsApi'

interface AntigravityAccountControlsProps {
    runnerId: string
    initialStatus: RunnerSettings['status']
    saving: boolean
    onAccountGuideOpened: () => void
    onAccountChecked: () => void
}

/** 등록된 실행기의 공식 Google 동의, 일회용 코드 제출 및 결과 확인 */
export function AntigravityAccountControls({
    runnerId, initialStatus, saving, onAccountGuideOpened, onAccountChecked,
}: AntigravityAccountControlsProps) {
    const codeId = useId()
    const codeInput = useRef<HTMLInputElement>(null)
    const activeRequest = useRef<AbortController | null>(null)
    const [status, setStatus] = useState(initialStatus)
    const [account, setAccount] = useState<AntigravityLoginState | null>(null)
    const [working, setWorking] = useState(false)
    const [error, setError] = useState<string | null>(null)
    const loginId = account?.login_id

    useEffect(() => () => activeRequest.current?.abort(), [])

    useEffect(() => {
        if (!loginId || working) return
        const controller = new AbortController()
        let timer: number

        /** 해당 세션만 다시 조회하고 완료 또는 실행기 변경 시 폴링 종료 */
        async function poll() {
            try {
                const latest = await requestAntigravityLogin(runnerId, 'status', controller.signal, loginId)
                if (controller.signal.aborted) return
                if (latest.state !== 'busy') setAccount(latest)
                if (latest.state === 'authenticated') setStatus('authenticated')
                if (latest.state === 'pending' || latest.state === 'busy') {
                    timer = window.setTimeout(() => { void poll() }, 1500)
                } else {
                    onAccountChecked()
                }
            } catch (failure) {
                if (controller.signal.aborted) return
                setError(getErrorMessage(failure, 'Google 로그인 상태를 확인하지 못했습니다.'))
                timer = window.setTimeout(() => { void poll() }, 4000)
            }
        }

        timer = window.setTimeout(() => { void poll() }, 800)
        return () => {
            controller.abort()
            window.clearTimeout(timer)
        }
    }, [runnerId, loginId, working, onAccountChecked])

    /** 실행기 변경으로 화면이 해제되면 사용자 조작의 응답 무시 */
    async function run(operation: (signal: AbortSignal) => Promise<void>) {
        if (activeRequest.current || saving) return
        const controller = new AbortController()
        activeRequest.current = controller
        setWorking(true)
        setError(null)
        try {
            await operation(controller.signal)
        } catch (failure) {
            if (!controller.signal.aborted) setError(getErrorMessage(failure, 'Google 로그인을 확인하지 못했습니다.'))
        } finally {
            activeRequest.current = null
            if (!controller.signal.aborted) setWorking(false)
        }
    }

    /** 승인 코드를 브라우저 입력에서 지우고 해당 공식 CLI 세션에 한 번 전달 */
    async function change(action: Exclude<AntigravityLoginAction, 'status'>) {
        const input = codeInput.current
        const code = action === 'submit' ? input?.value.trim() : undefined
        if (action === 'submit' && (!input || !code || !/^[A-Za-z0-9._~+/-]{1,512}$/.test(code))) {
            setError('Google에서 발급한 승인 코드를 입력해 주세요.')
            return
        }
        await run(async (signal) => {
            if (input) input.value = ''
            if (action === 'start') onAccountGuideOpened()
            const result = await requestAntigravityLogin(runnerId, action, signal, action === 'start' ? undefined : loginId, code)
            if (signal.aborted) return
            if (result.state === 'busy' && loginId) {
                setError(antigravityLoginLabels.busy)
                return
            }
            setAccount(result)
            if (result.state === 'authenticated') setStatus('authenticated')
            if (result.state !== 'pending') onAccountChecked()
        })
    }

    return (
        <div className="runtime-account-controls">
            <div className="runtime-profile-actions">
                <Badge tone={status === 'connection_error' ? 'warning' : 'neutral'}>{runnerStates[status]}</Badge>
                {account && <span role="status">{antigravityLoginLabels[account.state]}</span>}
                {!loginId && status !== 'authenticated' && (
                    <Button size="sm" disabled={working || saving} onClick={() => { void change('start') }}>Google로 로그인</Button>
                )}
                {loginId ? (
                    <Button size="sm" variant="ghost" disabled={working || saving}
                        onClick={() => { void change('cancel') }}>로그인 취소</Button>
                ) : (
                    <Button size="sm" variant="secondary" isLoading={working} disabled={working || saving} onClick={() => {
                        void run(async (signal) => {
                            const latest = await readAntigravityAccountStatus(runnerId, signal)
                            if (signal.aborted) return
                            setStatus(latest)
                            setAccount(null)
                            onAccountChecked()
                        })
                    }}>Google 연결 확인</Button>
                )}
            </div>
            {!loginId && status === 'authenticated' && (
                <details>
                    <summary>Google 계정 변경 안내</summary>
                    <p>운영 서버에서 전용 실행기를 중지하고 공식 CLI에서 로그아웃하세요. 실행기를 다시 시작한 뒤 연결을 확인하고 로그인하세요.</p>
                </details>
            )}
            {account?.auth_url && (
                <div className="runtime-profile-form">
                    <a href={account.auth_url} target="_blank" rel="noreferrer">Google 공식 동의 페이지 열기</a>
                    <div className="settings-field">
                        <label htmlFor={codeId}>Google 일회용 승인 코드</label>
                        <input id={codeId} ref={codeInput} type="password" autoComplete="off" maxLength={512}
                            disabled={working || saving} />
                    </div>
                    <Button size="sm" disabled={working || saving} onClick={() => { void change('submit') }}>승인 코드 제출</Button>
                </div>
            )}
            {loginId && !account?.auth_url && <p>공식 로그인 응답을 기다리는 중입니다.</p>}
            {error && <AlertBanner tone="warning" compact>{error}</AlertBanner>}
        </div>
    )
}
