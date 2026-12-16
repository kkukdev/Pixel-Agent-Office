import { useEffect, useState } from 'react'

import { logClientEvent } from '../log/clientLog'


export type ConnectionStatus = 'connecting' | 'connected' | 'reconnecting' | 'disconnected'


/**
 * `/api/events` SSE 스트림을 구독해 연결 상태와 작업 갱신 리비전을 제공하는 훅
 *
 * @param enabled 구독 활성화 여부(관리자 인증 완료 시 true)
 * @returns 실시간 연결 상태와 디바운스된 이벤트 리비전 번호
 */
export function useTaskEvents(enabled: boolean) {
    const [liveStatus, setLiveStatus] = useState<ConnectionStatus>('connecting')
    const [eventRevision, setEventRevision] = useState(0)

    useEffect(() => {
        if (!enabled) return

        const source = new EventSource('/api/events')
        let refreshTimer: number | undefined
        let hasConnectedOnce = false

        // 초기 스냅샷과 연달아 도착한 이벤트를 한 번의 조회로 처리
        function scheduleRefresh() {
            if (refreshTimer !== undefined) return

            refreshTimer = window.setTimeout(() => {
                refreshTimer = undefined
                setEventRevision((revision) => revision + 1)
            }, 100)
        }

        source.onopen = () => {
            const eventName = hasConnectedOnce ? 'sse_reconnected' : 'sse_connected'
            hasConnectedOnce = true
            setLiveStatus('connected')
            logClientEvent(eventName, { area: 'sse', path: '/api/events', status: 'connected' })
            scheduleRefresh()
        }
        source.onerror = () => {
            const nextStatus: ConnectionStatus = source.readyState === EventSource.CLOSED
                ? 'disconnected'
                : 'reconnecting'
            setLiveStatus(nextStatus)
            logClientEvent(
                'sse_connection_error',
                { area: 'sse', path: '/api/events', status: nextStatus },
                nextStatus === 'disconnected' ? 'error' : 'warn',
            )
        }
        source.addEventListener('task_snapshot', scheduleRefresh)
        source.addEventListener('task_status_changed', scheduleRefresh)

        return () => {
            source.close()
            window.clearTimeout(refreshTimer)
            setLiveStatus('connecting')
            logClientEvent('sse_closed', { area: 'sse', path: '/api/events', status: 'closed' })
        }
    }, [enabled])

    const connectionStatus: ConnectionStatus = enabled ? liveStatus : 'disconnected'

    return { connectionStatus, eventRevision }
}
