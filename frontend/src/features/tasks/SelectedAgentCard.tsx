import type { OfficeSeatOption } from '../../engine/world/officeSeat'
import { Badge } from '../../shared/ui'
import { PixelAvatar } from '../office/PixelAvatar'
import './SelectedAgentCard.css'


/**
 * 작업 지시 패널 상단에 선택된 좌석의 픽셀 아바타·역할·실행 상태·라우팅 방식을 요약하는 카드
 *
 * @param props 현재 선택된 좌석 옵션(미선택 시 안내 카드 표시)
 * @returns 선택 에이전트 요약 카드 JSX 요소
 */
export function SelectedAgentCard({
    selectedSeat,
}: {
    selectedSeat: OfficeSeatOption | undefined
}) {
    if (!selectedSeat) {
        return (
            <div className="selected-agent-card selected-agent-card--empty">
                <span className="selected-agent-empty-icon" aria-hidden="true">?</span>
                <div className="selected-agent-info">
                    <span className="selected-agent-empty-title">담당 에이전트를 선택해 주세요</span>
                    <span className="selected-agent-empty-desc">
                        오피스 캐릭터를 클릭하거나 아래 좌석 목록에서 대상을 고르면 명령을 보낼 수 있습니다.
                    </span>
                </div>
            </div>
        )
    }

    const routingDescription = selectedSeat.roleId === 'pm'
        ? 'PM 자동 계획 · 목표를 하위 작업으로 분해해 배분'
        : selectedSeat.roleId
            ? `직접 명령 · @${selectedSeat.roleId} 단독 실행`
            : '역할 미배정 · 설정을 확인해 주세요'

    return (
        <div className="selected-agent-card">
            <PixelAvatar
                appearance={selectedSeat.appearance}
                label={`${selectedSeat.roleLabel ?? '좌석'} 아바타`}
            />
            <div className="selected-agent-info">
                <div className="selected-agent-badges">
                    <Badge roleId={selectedSeat.roleId ?? undefined} tone="brand">
                        {selectedSeat.roleLabel ?? '미배정'}
                    </Badge>
                    <Badge
                        tone={selectedSeat.isRunning ? 'success' : 'neutral'}
                        dot
                        pulse={selectedSeat.isRunning}
                    >
                        {selectedSeat.isRunning ? '실행 중' : '대기'}
                    </Badge>
                </div>
                <span className="selected-agent-seat">{selectedSeat.seatLabel}</span>
                <span className="selected-agent-routing">{routingDescription}</span>
            </div>
        </div>
    )
}
