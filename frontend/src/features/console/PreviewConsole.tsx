/** Preview 빌드·HTTP 검사와 읽기 전용 진단 콘솔 */

import { useEffect, useRef, useState } from 'react'

import { checkLabels, consolePath, diagnosticLabels, mergeConsoleEntries, readConsoleBatch, statusLabels,
    type ConsoleEntry, type ConsoleSelection } from './consoleApi'
import './PreviewConsole.css'

/** 열린 콘솔만 선택된 실행의 이벤트를 구독하고 분리된 검사 결과 표시 */
export function PreviewConsole({ projectId, taskId, contentSha256, runId }: ConsoleSelection) {
    const [open, setOpen] = useState(false)
    const [connection, setConnection] = useState('연결 중')
    const [checks, setChecks] = useState<{ build: string; http: string } | null>(null)
    const [entries, setEntries] = useState<ConsoleEntry[]>([])
    const cursor = useRef(0)

    useEffect(() => {
        if (!open) return
        const selection = { projectId, taskId, contentSha256, runId }
        const stream = new EventSource(consolePath(selection))
        stream.onopen = () => setConnection('연결됨')
        stream.onerror = () => setConnection('연결을 다시 확인하는 중')
        stream.addEventListener('preview_console_batch', (event: MessageEvent<string>) => {
            const batch = readConsoleBatch(event, selection)
            const last = batch?.events.at(-1)
            if (!batch || !last || last.seq <= cursor.current) return
            cursor.current = last.seq
            setEntries((previous) => mergeConsoleEntries(previous, batch.events))
            setChecks({ build: checkLabels[batch.build], http: checkLabels[batch.http] })
        })
        // 접기·실행 전환 시 이전 EventSource의 재연결과 종료 이벤트 차단
        return () => stream.close()
    }, [open, projectId, taskId, contentSha256, runId])

    return <details className="preview-console" onToggle={(event) => {
        const next = event.currentTarget.open
        if (next) setConnection('연결 중')
        setOpen(next)
    }}>
        <summary>Preview 콘솔</summary>
        {open && <>
            <p role="status">{connection}</p>
            <dl>
                <div><dt>정적 빌드 검사</dt><dd>{checks?.build ?? '대기'}</dd></div>
                <div><dt>내부 HTTP 검사</dt><dd>{checks?.http ?? '대기'}</dd></div>
            </dl>
            {entries.length === 0 ? <p>기록된 빌드 단계가 없습니다.</p>
                : <ol className="preview-console-log" aria-label="Preview 실행 로그" tabIndex={0}>
                    {entries.map((entry) => <li key={entry.seq}>
                        <time dateTime={new Date(entry.observed_at * 1000).toISOString()}>
                            {new Date(entry.observed_at * 1000).toLocaleTimeString()}
                        </time>{' '}{statusLabels[entry.status]}
                        {entry.diagnostic && <span> · {diagnosticLabels[entry.diagnostic]}</span>}
                    </li>)}
                </ol>}
        </>}
    </details>
}
