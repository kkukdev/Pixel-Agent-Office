import type { ConnectionStatus } from '../shared/api/useTaskEvents'
import { AlertBanner, Button } from '../shared/ui'
import './SystemStatusBanners.css'


interface SystemStatusBannersProps {
    isConnected: boolean
    connectionStatus: ConnectionStatus
    seatSettingsError: string
    onRetrySeatSettings: () => void
    onReloadPage: () => void
}


/**
 * SSE 재연결·연결 끊김 및 좌석 설정 조회 실패 시 상단 시스템 경고 배너를 모아 표시하는 컴포넌트
 *
 * @param props GitHub 연결 여부·SSE 상태·좌석 설정 오류 및 재시도/새로고침 콜백
 * @returns 시스템 상태 알림 묶음 또는 이상 없을 시 null
 */
export function SystemStatusBanners({
    isConnected,
    connectionStatus,
    seatSettingsError,
    onRetrySeatSettings,
    onReloadPage,
}: SystemStatusBannersProps) {
    if (!isConnected) return null

    const showReconnecting = connectionStatus === 'reconnecting'
    const showDisconnected = connectionStatus === 'disconnected'
    const showSeatError = Boolean(seatSettingsError)

    if (!showReconnecting && !showDisconnected && !showSeatError) {
        return null
    }

    return (
        <div className="system-status-banners" aria-label="시스템 상태 알림">
            {showReconnecting && (
                <AlertBanner tone="warning" compact title="실시간 연결 재시도 중">
                    서버 이벤트 스트림에 다시 연결하고 있습니다. 복구되면 캐릭터와 작업 목록이 자동으로 재동기화됩니다.
                </AlertBanner>
            )}

            {showDisconnected && (
                <AlertBanner
                    tone="danger"
                    compact
                    title="실시간 연결이 끊겼습니다"
                    action={
                        <Button variant="secondary" size="sm" onClick={onReloadPage}>
                            새로고침
                        </Button>
                    }
                >
                    로그인 세션이 만료되었거나 네트워크 연결이 종료되었습니다. 연결 상태를 확인해 주세요.
                </AlertBanner>
            )}

            {showSeatError && (
                <AlertBanner
                    tone="danger"
                    compact
                    title="좌석 설정을 불러오지 못했습니다"
                    action={
                        <Button variant="secondary" size="sm" onClick={onRetrySeatSettings}>
                            좌석 설정 다시 불러오기
                        </Button>
                    }
                >
                    {seatSettingsError} 현재 배치를 유지합니다.
                </AlertBanner>
            )}
        </div>
    )
}
