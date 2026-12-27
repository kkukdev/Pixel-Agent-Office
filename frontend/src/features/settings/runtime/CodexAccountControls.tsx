import { useEffect, useRef, useState } from 'react'

import { getErrorMessage } from '../../../shared/api/apiClient'
import { AlertBanner, Button, ConfirmDialog } from '../../../shared/ui'
import { codexAccountLabels, requestCodexAccount, type CodexAccountAction, type CodexAccountState } from './codexAccountApi'

interface CodexAccountControlsProps {
    runnerId: string
    saving: boolean
    onAccountChanged: () => void
}

/** 등록된 실행기의 공식 로그인, 동의 대기, 취소 및 계정 연결 해제 */
export function CodexAccountControls({ runnerId, saving, onAccountChanged }: CodexAccountControlsProps) {
    const [account, setAccount] = useState<CodexAccountState | null>(null)
    const [approvalUrl, setApprovalUrl] = useState<string | null>(null)
    const [error, setError] = useState<string | null>(null)
    const [working, setWorking] = useState(false)
    const [confirmOpen, setConfirmOpen] = useState(false)
    const currentRequest = useRef<AbortController | null>(null)
    const state = account?.state

    useEffect(() => () => currentRequest.current?.abort(), [])

    useEffect(() => {
        if (working || (state && state !== 'pending' && state !== 'busy')) return
        const controller = new AbortController()
        let timer: number | undefined

        /** 현재 연결의 대기 상태만 주기적으로 확인하고 종료 상태에서 폴링 중단 */
        async function refresh() {
            try {
                const latest = await requestCodexAccount(runnerId, 'status', controller.signal)
                if (controller.signal.aborted) return
                setAccount(latest)
                setError(null)
                if (latest.state === 'pending' || latest.state === 'busy') {
                    timer = window.setTimeout(() => { void refresh() }, 2000)
                } else {
                    setApprovalUrl(null)
                    if (state && state !== latest.state) onAccountChanged()
                }
            } catch (failure) {
                if (controller.signal.aborted) return
                setError(getErrorMessage(failure, 'Codex 연결 상태를 확인하지 못했습니다.'))
                if (state === 'pending') timer = window.setTimeout(() => { void refresh() }, 4000)
            }
        }

        timer = window.setTimeout(() => { void refresh() }, state ? 2000 : 0)
        return () => {
            window.clearTimeout(timer)
            controller.abort()
        }
    }, [runnerId, state, working, onAccountChanged])

    /** 사용자 클릭에서 탭을 먼저 열고 검증된 공식 동의 주소로 이동 */
    async function change(action: Exclude<CodexAccountAction, 'status'>) {
        if (currentRequest.current || saving) return
        const popup = action === 'start' ? window.open('about:blank', '_blank') : null
        if (popup) {
            popup.opener = null
            const referrer = popup.document.createElement('meta')
            referrer.name = 'referrer'
            referrer.content = 'no-referrer'
            popup.document.head.append(referrer)
        }
        const controller = new AbortController()
        currentRequest.current = controller
        setWorking(true)
        setError(null)
        let opened = false
        try {
            const result = await requestCodexAccount(runnerId, action, controller.signal,
                action === 'cancel' ? account?.login_id : undefined)
            if (controller.signal.aborted) return
            setAccount(result)
            setApprovalUrl(result.auth_url ?? null)
            if (state !== result.state) onAccountChanged()
            if (popup && !popup.closed && result.auth_url) {
                popup.location.replace(result.auth_url)
                opened = true
            }
        } catch (failure) {
            if (!controller.signal.aborted) setError(getErrorMessage(failure, 'Codex 계정 연결을 변경하지 못했습니다.'))
        } finally {
            if (!opened) popup?.close()
            currentRequest.current = null
            if (!controller.signal.aborted) setWorking(false)
        }
    }

    const connected = state === 'authenticated' || state === 'plan_unconfirmed'
    const stateMessage = state ? codexAccountLabels[state] : (error ? null : 'Codex 계정 확인 중')
    return (
        <div className="runtime-profile-actions runtime-runner-actions">
            {stateMessage && <span role="status">{stateMessage}</span>}
            {!connected && state !== 'unsupported_version' && state !== 'unavailable' && (
                <Button size="sm" disabled={working || saving || state === 'busy'}
                    onClick={() => { void change('start') }}>
                    {state === 'pending' ? '동의 페이지 열기' : state === 'login_required' || !state ? 'ChatGPT로 로그인' : '로그인 다시 시도'}
                </Button>
            )}
            {state === 'pending' && (
                <Button size="sm" disabled={working || saving} onClick={() => { void change('cancel') }}>로그인 취소</Button>
            )}
            {connected && (
                <Button size="sm" disabled={working || saving} onClick={() => setConfirmOpen(true)}>ChatGPT 연결 해제</Button>
            )}
            {approvalUrl && <a href={approvalUrl} target="_blank" rel="noreferrer">공식 동의 페이지</a>}
            {error && <AlertBanner tone="danger" compact>{error}</AlertBanner>}
            <ConfirmDialog
                open={confirmOpen}
                title="Codex의 ChatGPT 연결 해제"
                description="이 Codex 실행기에서 ChatGPT 계정을 로그아웃합니다. 다시 연결하려면 브라우저에서 로그인하세요."
                confirmLabel="연결 해제"
                isPending={working}
                onConfirm={() => { setConfirmOpen(false); void change('logout') }}
                onCancel={() => setConfirmOpen(false)}
            />
        </div>
    )
}
