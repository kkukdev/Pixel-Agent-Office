/** 현재 Workspace 스냅샷의 Preview 상태와 실행 제어 */

import { useEffect, useRef, useState } from 'react'

import { getErrorMessage } from '../../shared/api/apiClient'
import { AlertBanner, Button } from '../../shared/ui'
import { ArtifactAction, savePreviewArtifact } from '../artifacts'
import { PreviewConsole } from '../console'
import { changePreview, previewLabels, readPreview, type PreviewState } from './previewApi'
import './PreviewControls.css'

interface PreviewControlsProps {
    projectId: string
    taskId: string
    contentSha256: string
    onArtifactSaved: () => void
}

const activeStatuses = new Set(['queued', 'building', 'checking', 'ready', 'stopping'])
const terminalStatuses = new Set(['stopped', 'expired', 'build_failed', 'health_failed'])

/** 스냅샷마다 독립적으로 폴링하고 실행 전이 중에 이전 열기 주소를 숨김 */
export function PreviewControls({ projectId, taskId, contentSha256, onArtifactSaved }: PreviewControlsProps) {
    const [state, setState] = useState<PreviewState | null>(null)
    const [readError, setReadError] = useState<string | null>(null)
    const [actionError, setActionError] = useState<string | null>(null)
    const [busy, setBusy] = useState(false)
    const current = useRef<AbortController | null>(null)
    const selection = { project_id: projectId, task_id: taskId, content_sha256: contentSha256 }

    useEffect(() => {
        if (busy) return
        const controller = new AbortController()
        let timer: number
        const snapshot = { project_id: projectId, task_id: taskId, content_sha256: contentSha256 }
        /** 앞 요청이 끝난 뒤만 다시 조회하고 패널이 닫히면 예약 취소 */
        async function poll() {
            try {
                const next = await readPreview(snapshot, controller.signal)
                if (!controller.signal.aborted) {
                    setState(next)
                    setReadError(null)
                }
            } catch (error) {
                if (!controller.signal.aborted) setReadError(getErrorMessage(error, 'Preview 상태를 확인하지 못했습니다.'))
            } finally {
                if (!controller.signal.aborted) timer = window.setTimeout(() => void poll(), 2500)
            }
        }
        void poll()
        return () => {
            controller.abort()
            window.clearTimeout(timer)
        }
    }, [busy, projectId, taskId, contentSha256])

    useEffect(() => () => current.current?.abort(), [])

    /** 명령을 하나씩 보내고 성공·실패 모두 최신 상태 다시 조회 */
    async function execute(action: 'start' | 'stop' | 'rebuild') {
        if (current.current) return
        const controller = new AbortController()
        current.current = controller
        setBusy(true)
        setActionError(null)
        try {
            await changePreview(selection, action, state?.run ?? null, controller.signal)
        } catch (error) {
            if (!controller.signal.aborted) setActionError(getErrorMessage(error, 'Preview 요청을 처리하지 못했습니다.'))
        } finally {
            if (!controller.signal.aborted) {
                current.current = null
                // 같은 실행을 중지할 때 콘솔 구독을 유지하고 이전 링크만 제거
                setState((value) => value && { ...value, open_url: null })
                setBusy(false)
            }
        }
    }

    const run = state?.run
    const matches = run?.content_sha256 === contentSha256
    const active = run && activeStatuses.has(run.status)
    const link = busy || readError ? null : state?.open_url
    if (state && !state.can_start && !run && !readError) return null
    return (
        <section className="workspace-live-preview" aria-label="Live Preview">
            <div className="workspace-live-preview-actions">
                <strong>Live Preview</strong>
                <span role="status">{busy ? '요청 처리 중' : readError ? '상태 확인 실패' : run
                    ? `${matches ? '' : '이전 스냅샷 · '}${previewLabels[run.status]}` : state ? '실행 없음' : '상태 확인 중'}</span>
                {state?.can_start && (!run || terminalStatuses.has(run.status)) && (
                    <Button size="sm" disabled={busy || Boolean(readError)} onClick={() => void execute('start')}>실행</Button>
                )}
                {active && run.status !== 'stopping' && (
                    <Button size="sm" disabled={busy || Boolean(readError)} onClick={() => void execute('stop')}>중지</Button>
                )}
                {state?.can_start && matches && run.status !== 'stopping' && (
                    <Button size="sm" disabled={busy || Boolean(readError)} onClick={() => void execute('rebuild')}>재빌드</Button>
                )}
                {link && <a href={link} target="_blank" rel="noopener noreferrer">새 탭에서 열기</a>}
            </div>
            {run?.status === 'ready' && matches && state?.can_start && !link && !busy && !readError && (
                <p className="workspace-note">Preview 인증 주소를 사용할 수 없습니다.</p>
            )}
            {(actionError || readError) && <AlertBanner compact>{actionError || readError}</AlertBanner>}
            {run && matches && <>
                <PreviewConsole key={run.run_id} projectId={projectId} taskId={taskId} contentSha256={contentSha256} runId={run.run_id} />
                {!busy && !readError && (run.status === 'ready' || terminalStatuses.has(run.status)) && (
                    <ArtifactAction key={`${run.run_id}/${run.status}`} label="Preview 리포트 보관" onComplete={onArtifactSaved}
                        execute={(signal) => savePreviewArtifact({ projectId, taskId, contentSha256 }, run.run_id, signal)} />
                )}
            </>}
        </section>
    )
}
