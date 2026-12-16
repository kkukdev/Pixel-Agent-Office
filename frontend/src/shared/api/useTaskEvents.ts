import { useEffect, useState } from 'react'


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

        // 초기 스냅샷과 연달아 도착한 이벤트를 한 번의 조회로 처리
        function scheduleRefresh() {
            if (refreshTimer !== undefined) return

            refreshTimer = window.setTimeout(() => {
                refreshTimer = undefined
                setEventRevision((revision) => revision + 1)
            }, 100)
        }

        source.onopen = () => {
            setLiveStatus('connected')
            scheduleRefresh()
        }
        source.onerror = () => {
            setLiveStatus(
                source.readyState === EventSource.CLOSED ? 'disconnected' : 'reconnecting',
            )
        }
        source.addEventListener('task_snapshot', scheduleRefresh)
        source.addEventListener('task_status_changed', scheduleRefresh)

        return () => {
            source.close()
            window.clearTimeout(refreshTimer)
            setLiveStatus('connecting')
        }
    }, [enabled])

    const connectionStatus: ConnectionStatus = enabled ? liveStatus : 'disconnected'

    return { connectionStatus, eventRevision }
}
