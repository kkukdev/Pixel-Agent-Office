/** 중복 실행을 방지하는 산출물 보관·다운로드 동작 */

import { useEffect, useRef, useState } from 'react'

import { getErrorMessage } from '../../shared/api/apiClient'
import { AlertBanner, Button } from '../../shared/ui'

/** 패널을 닫으면 요청을 취소하고 보관 또는 다운로드 실패 표시 */
export function ArtifactAction({ label, execute, onComplete }: {
    label: string; execute: (signal: AbortSignal) => Promise<void>; onComplete?: () => void
}) {
    const pending = useRef<AbortController | null>(null)
    const [busy, setBusy] = useState(false)
    const [error, setError] = useState<string | null>(null)
    const [saved, setSaved] = useState(false)
    useEffect(() => () => pending.current?.abort(), [])

    /** 진행 중인 동작을 재실행하지 않고 승인된 응답 뒤 목록 갱신 */
    async function run() {
        if (pending.current) return
        const controller = new AbortController()
        pending.current = controller
        setBusy(true)
        setError(null)
        setSaved(false)
        try {
            await execute(controller.signal)
            if (!controller.signal.aborted && onComplete) {
                onComplete()
                setSaved(true)
            }
        } catch (error) {
            if (!controller.signal.aborted) setError(getErrorMessage(error, '산출물 요청을 처리하지 못했습니다.'))
        } finally {
            pending.current = null
            if (!controller.signal.aborted) setBusy(false)
        }
    }

    return <div>
        <Button size="sm" isLoading={busy} onClick={() => void run()}>{label}</Button>
        {saved && <span role="status"> 보관 완료</span>}
        {error && <AlertBanner tone="warning" compact>{error}</AlertBanner>}
    </div>
}
