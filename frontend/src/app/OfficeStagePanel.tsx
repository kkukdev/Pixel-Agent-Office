import type { DeveloperSeatStatus, OfficeControls } from '../engine/world/createOfficeLayout'
import {
    OFFICE_UPPER_CENTER_SEAT_ID,
    type OfficeSeatOption,
} from '../engine/world/officeSeat'
import { OfficeCanvas } from '../features/office/OfficeCanvas'
import { Badge, Button, Panel, type BadgeTone } from '../shared/ui'
import type { DeveloperWorkload } from './WorkspaceView'


const DEVELOPER_BADGE_TONE: Record<DeveloperSeatStatus, BadgeTone> = {
    running: 'success',
    queued: 'warning',
    idle: 'neutral',
    unknown: 'neutral',
}


export interface OfficeStagePanelProps {
    isConnected: boolean
    seatOptions: OfficeSeatOption[]
    officeControls: OfficeControls | null
    developerStatus: DeveloperSeatStatus
    developerWorkload: DeveloperWorkload | null
    onSeatSelect: (seatId: string) => void
    onOfficeReady: (controls: OfficeControls) => void
}


/**
 * 픽셀 오피스 캔버스, Developer 작업량 배지, 조작 안내 및 이동 시연 푸터 패널
 *
 * @param props 연결 상태, 좌석 목록, 오피스 제어 객체 및 선택 콜백
 * @returns 오피스 스테이지 패널 JSX 요소
 */
export function OfficeStagePanel({
    isConnected,
    seatOptions,
    officeControls,
    developerStatus,
    developerWorkload,
    onSeatSelect,
    onOfficeReady,
}: OfficeStagePanelProps) {
    const developerStatusText = developerStatus !== 'unknown' && developerWorkload
        ? `Developer · 실행 ${developerWorkload.running} · 대기 ${developerWorkload.queued}`
        : 'Developer 상태 미확인'

    const canPlayDemo = Boolean(
        officeControls?.playMovementDemo
        && seatOptions.some(({ id }) => id === OFFICE_UPPER_CENTER_SEAT_ID),
    )

    return (
        <Panel
            id="office-view"
            className="workspace-stage-panel"
            title={isConnected ? '픽셀 오피스' : '오피스 미리보기'}
            titleId="office-title"
            subtitle="15석 실시간 에이전트 작업 공간"
            actions={
                isConnected ? (
                    <Badge
                        tone={DEVELOPER_BADGE_TONE[developerStatus]}
                        dot
                        pulse={developerStatus === 'running'}
                        mono
                        role="status"
                    >
                        {developerStatusText}
                    </Badge>
                ) : (
                    <Badge tone="brand">15 Seats</Badge>
                )
            }
        >
            <OfficeCanvas
                onSeatSelect={onSeatSelect}
                onOfficeReady={onOfficeReady}
            />

            <div className="workspace-stage-footer">
                <span className="workspace-stage-hint">
                    좌석 클릭·탭으로 담당자 선택 · 휠/핀치 또는 우측 하단 HUD로 확대·이동
                </span>
                <div className="workspace-stage-actions">
                    <Button
                        variant="ghost"
                        size="sm"
                        disabled={!canPlayDemo}
                        onClick={() => officeControls?.playMovementDemo?.()}
                    >
                        이동 시연
                    </Button>
                </div>
            </div>
        </Panel>
    )
}
