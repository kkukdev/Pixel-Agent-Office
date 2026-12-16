import type { OfficeSeatOption, OfficeSeatVisualStatus } from '../../engine/world/officeSeat'
import { Badge, Button, type BadgeTone } from '../../shared/ui'
import { PixelAvatar } from './PixelAvatar'
import './MobileSeatSheet.css'


interface MobileSeatSheetProps {
    seat: OfficeSeatOption
    seatStatus: OfficeSeatVisualStatus
    onDispatchCommand: () => void
    onOpenApprovals?: () => void
    onDismiss: () => void
}


const statusBadgeMeta: Record<OfficeSeatVisualStatus, { label: string; tone: BadgeTone; pulse: boolean }> = {
    idle: { label: '대기', tone: 'neutral', pulse: false },
    queued: { label: '작업 대기', tone: 'warning', pulse: false },
    running: { label: '실행 중', tone: 'success', pulse: true },
    waiting_approval: { label: '승인 대기', tone: 'warning', pulse: true },
    failed: { label: '오류 확인', tone: 'danger', pulse: false },
}


/**
 * 모바일 오피스 화면에서 좌석 선택 시 역할·상태 요약과 작업 지시 바로가기를 제공하는 하단 시트
 *
 * @param props 선택 좌석 정보, 좌석 상태 및 작업 지시·승인 확인·닫기 콜백
 * @returns 모바일 좌석 빠른 작업 aside 요소
 */
export function MobileSeatSheet({
    seat,
    seatStatus,
    onDispatchCommand,
    onOpenApprovals,
    onDismiss,
}: MobileSeatSheetProps) {
    const statusInfo = statusBadgeMeta[seatStatus]
    const routingSummary = seat.roleId === 'pm'
        ? 'PM 자동 계획 · 목표를 하위 단계로 배분'
        : seat.roleId
            ? `직접 명령 · @${seat.roleId} 단독 실행`
            : '역할이 배정되지 않은 좌석입니다.'

    return (
        <aside
            className="mobile-seat-sheet"
            aria-label="선택된 좌석 빠른 작업"
            aria-live="polite"
        >
            <div className="mobile-seat-sheet-top">
                <div className="mobile-seat-sheet-profile">
                    <PixelAvatar
                        appearance={seat.appearance}
                        label={`${seat.roleLabel ?? '좌석'} 아바타`}
                    />
                    <div className="mobile-seat-sheet-info">
                        <div className="mobile-seat-sheet-badges">
                            <Badge roleId={seat.roleId ?? undefined} tone="brand">
                                {seat.roleLabel ?? '미배정'}
                            </Badge>
                            <Badge tone={statusInfo.tone} dot pulse={statusInfo.pulse}>
                                {statusInfo.label}
                            </Badge>
                        </div>
                        <span className="mobile-seat-sheet-seat">{seat.seatLabel}</span>
                        <span className="mobile-seat-sheet-routing">{routingSummary}</span>
                    </div>
                </div>

                <Button
                    variant="ghost"
                    size="sm"
                    className="mobile-seat-sheet-close"
                    aria-label="좌석 시트 닫기"
                    onClick={onDismiss}
                >
                    ✕
                </Button>
            </div>

            <div className="mobile-seat-sheet-actions">
                {seatStatus === 'waiting_approval' && onOpenApprovals && (
                    <Button variant="secondary" onClick={onOpenApprovals}>
                        승인 대기 확인
                    </Button>
                )}
                <Button
                    variant="primary"
                    disabled={!seat.roleId}
                    onClick={onDispatchCommand}
                >
                    {seat.roleId ? '작업 지시 →' : '역할 미배정'}
                </Button>
            </div>
        </aside>
    )
}
