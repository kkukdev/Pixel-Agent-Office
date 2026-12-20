import type { OfficeSeatOption } from '../../engine/world/officeSeat'
import { Badge } from '../../shared/ui'
import { PixelAvatar } from '../office/PixelAvatar'
import './SelectedAgentCard.css'


/**
 * 작업 지시 패널 상단에 선택된 역할의 픽셀 아바타·가용 좌석·실행 상태·라우팅 방식을 요약하는 카드
 *
 * @param props 현재 선택된 대표 좌석 옵션 및 역할 전체 좌석 통계
 * @returns 선택 에이전트 요약 카드 JSX 요소
 */
export function SelectedAgentCard({
    selectedSeat,
    roleStats,
}: {
    selectedSeat: OfficeSeatOption | undefined
    roleStats?: {
        totalSeats: number
        runningSeats: number
    }
}) {
    if (!selectedSeat) {
        return (
            <div className="selected-agent-card selected-agent-card--empty">
                <span className="selected-agent-empty-icon" aria-hidden="true">?</span>
                <div className="selected-agent-info">
                    <span className="selected-agent-empty-title">담당 역할을 선택해 주세요</span>
                    <span className="selected-agent-empty-desc">
                        오피스 캐릭터를 클릭하거나 아래 역할 목록에서 대상을 고르면 명령을 보낼 수 있습니다.
                    </span>
                </div>
            </div>
        )
    }

    const totalSeats = roleStats?.totalSeats ?? 1
    const runningSeats = roleStats?.runningSeats ?? (selectedSeat.isRunning ? 1 : 0)
    const idleSeats = Math.max(totalSeats - runningSeats, 0)
    const isAnyRunning = runningSeats > 0
    const seatAllocationSummary = totalSeats > 1
        ? `빈 좌석에 자동 배정 (${totalSeats}석 중 ${idleSeats}석 대기)`
        : selectedSeat.seatLabel

    const routingDescription = selectedSeat.roleId === 'pm'
        ? 'PM 자동 계획 · 목표를 하위 작업으로 분해해 배분'
        : selectedSeat.roleId
            ? `직접 명령 · @${selectedSeat.roleId} 단독 실행`
            : '역할 미배정 · 설정을 확인해 주세요'

    return (
        <div className="selected-agent-card">
            <PixelAvatar
                appearance={selectedSeat.appearance}
                label={`${selectedSeat.roleLabel ?? '역할'} 아바타`}
            />
            <div className="selected-agent-info">
                <div className="selected-agent-badges">
                    <Badge roleId={selectedSeat.roleId ?? undefined} tone="brand">
                        {selectedSeat.roleLabel ?? '미배정'}
                    </Badge>
                    <Badge
                        tone={isAnyRunning ? 'success' : 'neutral'}
                        dot
                        pulse={isAnyRunning}
                    >
                        {isAnyRunning
                            ? (totalSeats > 1 ? `${runningSeats}/${totalSeats} 실행 중` : '실행 중')
                            : '대기'}
                    </Badge>
                </div>
                <span className="selected-agent-seat">{seatAllocationSummary}</span>
                <span className="selected-agent-routing">{routingDescription}</span>
            </div>
        </div>
    )
}
