import { OFFICE_MAX_ZOOM, OFFICE_MIN_ZOOM } from './bindOfficeViewport'
import type { OfficeSeatHover, OfficeSeatVisualStatus } from '../../engine/world/officeSeat'
import { Badge, type BadgeTone } from '../../shared/ui'


const seatStatusBadge: Record<OfficeSeatVisualStatus, { label: string; tone: BadgeTone; pulse: boolean }> = {
    idle: { label: '대기', tone: 'neutral', pulse: false },
    queued: { label: '대기열', tone: 'warning', pulse: false },
    running: { label: '실행 중', tone: 'success', pulse: true },
    waiting_approval: { label: '승인 대기', tone: 'warning', pulse: true },
    failed: { label: '실패', tone: 'danger', pulse: false },
}


/**
 * 오피스 좌석 호버 시 역할·상태·좌석명을 표시하는 플로팅 툴팁
 *
 * @param props 호버된 좌석 좌표·역할·상태 정보
 * @returns 좌석 호버 툴팁 요소
 */
export function OfficeSeatTooltip({ hoveredSeat }: { hoveredSeat: OfficeSeatHover }) {
    const clampedLeft = Math.max(14, Math.min(86, hoveredSeat.xRatio * 100))
    const clampedTop = Math.max(4, Math.min(92, hoveredSeat.yRatio * 100))
    const placeBelow = hoveredSeat.yRatio < 0.2
    const hoverStatusInfo = seatStatusBadge[hoveredSeat.status]

    return (
        <div
            className={`office-seat-tooltip${placeBelow ? ' office-seat-tooltip--below' : ''}`}
            style={{ left: `${clampedLeft}%`, top: `${clampedTop}%` }}
            aria-hidden="true"
        >
            <div className="office-seat-tooltip-top">
                <Badge roleId={hoveredSeat.roleId ?? undefined} tone="brand">
                    {hoveredSeat.roleLabel ?? '미배정 좌석'}
                </Badge>
                <Badge
                    tone={hoverStatusInfo.tone}
                    dot
                    pulse={hoverStatusInfo.pulse}
                >
                    {hoverStatusInfo.label}
                </Badge>
            </div>
            <span className="office-seat-tooltip-seat">{hoveredSeat.seatLabel}</span>
        </div>
    )
}


/**
 * 오피스 상태 아이콘과 구역별 역할 배치를 안내하는 범례 팝오버
 *
 * @returns 범례 팝오버 aside 요소
 */
export function OfficeLegendPopover() {
    const assetBase = `${import.meta.env.BASE_URL}assets/custom/`

    return (
        <aside
            id="office-legend-popover"
            className="office-legend-popover"
            aria-label="오피스 상태 및 역할 범례"
            onPointerDown={(event) => event.stopPropagation()}
        >
            <div className="office-legend-section">
                <h3 className="office-legend-heading">상태 표시</h3>
                <ul className="office-legend-list">
                    <li className="office-legend-item">
                        <img className="office-legend-icon" src={`${assetBase}status_running.png`} alt="" />
                        <span>실행 중 · 타이핑/독서 및 모니터 켜짐</span>
                    </li>
                    <li className="office-legend-item">
                        <img className="office-legend-icon" src={`${assetBase}status_approval.png`} alt="" />
                        <span>승인 대기 또는 대기열</span>
                    </li>
                    <li className="office-legend-item">
                        <img className="office-legend-icon" src={`${assetBase}status_failed.png`} alt="" />
                        <span>작업 실패</span>
                    </li>
                    <li className="office-legend-item">
                        <span className="office-legend-swatch" aria-hidden="true" />
                        <span>선택된 좌석 (작업 지시 대상)</span>
                    </li>
                </ul>
            </div>

            <div className="office-legend-section">
                <h3 className="office-legend-heading">구역별 역할</h3>
                <div className="office-legend-roles">
                    <Badge roleId="pm">PM · 중앙 상단</Badge>
                    <Badge roleId="planner">Planner · 중앙 위</Badge>
                    <Badge roleId="researcher">Researcher · 중앙 위</Badge>
                    <Badge roleId="developer">Developer · 중앙 아래</Badge>
                    <Badge roleId="qa">QA · 프로젝트실</Badge>
                    <Badge roleId="editor">Editor · 프로젝트실</Badge>
                </div>
            </div>
        </aside>
    )
}


/**
 * 오피스 확대·축소·초기화·범례 토글 버튼을 제공하는 뷰포트 툴바
 *
 * @param props 현재 배율, 범례 열림 상태 및 조작 콜백
 * @returns 뷰포트 조작 HUD 툴바
 */
export function OfficeViewportHud({
    zoomScale,
    legendOpen,
    onZoomOut,
    onZoomIn,
    onReset,
    onToggleLegend,
}: {
    zoomScale: number
    legendOpen: boolean
    onZoomOut: () => void
    onZoomIn: () => void
    onReset: () => void
    onToggleLegend: () => void
}) {
    const zoomPercent = Math.round(zoomScale * 100)

    return (
        <div
            className="office-viewport-hud"
            role="toolbar"
            aria-label="오피스 뷰포트 조작"
            onPointerDown={(event) => event.stopPropagation()}
        >
            <button
                type="button"
                className="office-hud-btn"
                aria-label="오피스 축소"
                disabled={zoomScale <= OFFICE_MIN_ZOOM + 0.001}
                onClick={onZoomOut}
            >
                -
            </button>
            <span className="office-hud-scale" aria-live="polite">
                {zoomPercent}%
            </span>
            <button
                type="button"
                className="office-hud-btn"
                aria-label="오피스 확대"
                disabled={zoomScale >= OFFICE_MAX_ZOOM - 0.001}
                onClick={onZoomIn}
            >
                +
            </button>
            <span className="office-hud-divider" aria-hidden="true" />
            <button
                type="button"
                className="office-hud-btn"
                onClick={onReset}
            >
                전체 보기
            </button>
            <button
                type="button"
                className="office-hud-btn"
                aria-expanded={legendOpen}
                aria-controls="office-legend-popover"
                onClick={onToggleLegend}
            >
                범례
            </button>
        </div>
    )
}
