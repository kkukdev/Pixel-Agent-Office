import { Application } from 'pixi.js'
import { useEffect, useRef, useState } from 'react'

import {
    bindOfficeViewport,
    OFFICE_MAX_ZOOM,
    OFFICE_MIN_ZOOM,
} from './bindOfficeViewport'
import { createOfficeLayout, OFFICE_MAP_SIZE } from '../../engine/world/createOfficeLayout'
import type { OfficeControls } from '../../engine/world/createOfficeLayout'
import type { OfficeSeatHover, OfficeSeatVisualStatus } from '../../engine/world/officeSeat'
import { Badge, type BadgeTone } from '../../shared/ui'
import './OfficeCanvas.css'


const seatStatusBadge: Record<OfficeSeatVisualStatus, { label: string; tone: BadgeTone; pulse: boolean }> = {
    idle: { label: '대기', tone: 'neutral', pulse: false },
    queued: { label: '대기열', tone: 'warning', pulse: false },
    running: { label: '실행 중', tone: 'success', pulse: true },
    waiting_approval: { label: '승인 대기', tone: 'warning', pulse: true },
    failed: { label: '실패', tone: 'danger', pulse: false },
}

type ViewportHandle = ReturnType<typeof bindOfficeViewport>


export function OfficeCanvas({
    onSeatSelect,
    onOfficeReady,
}: {
    onSeatSelect: (seatId: string) => void
    onOfficeReady: (controls: OfficeControls) => void
}) {
    const hostRef = useRef<HTMLDivElement>(null)
    const viewportRef = useRef<ViewportHandle | null>(null)
    const onSeatSelectRef = useRef(onSeatSelect)
    const onOfficeReadyRef = useRef(onOfficeReady)
    const [loadFailed, setLoadFailed] = useState(false)
    const [hoveredSeat, setHoveredSeat] = useState<OfficeSeatHover | null>(null)
    const [zoomScale, setZoomScale] = useState(OFFICE_MIN_ZOOM)
    const [legendOpen, setLegendOpen] = useState(false)

    useEffect(() => {
        onSeatSelectRef.current = onSeatSelect
        onOfficeReadyRef.current = onOfficeReady
    }, [onSeatSelect, onOfficeReady])

    useEffect(() => {
        if (!legendOpen) return
        function onKeyDown(event: KeyboardEvent) {
            if (event.key === 'Escape') {
                setLegendOpen(false)
            }
        }
        window.addEventListener('keydown', onKeyDown)
        return () => window.removeEventListener('keydown', onKeyDown)
    }, [legendOpen])

    useEffect(() => {
        const host = hostRef.current
        if (!host) return

        const app = new Application()

        let disposed = false
        let initialized = false
        let viewport: ViewportHandle | undefined

        function disposeViewport() {
            viewport?.destroy()
            viewport = undefined
            viewportRef.current = null
        }

        async function mountCanvas() {
            try {
                await app.init({
                    ...OFFICE_MAP_SIZE,
                    backgroundColor: 0x121a22,
                    // 필요할 때만 렌더링하고 실행 중 애니메이션이 있을 때만 ticker를 켠다.
                    autoStart: false,
                })

                if (disposed) {
                    app.destroy({ removeView: true }, { children: true })
                    return
                }

                initialized = true

                const {
                    office,
                    seatOptions,
                    applySeatAssignments,
                    playMovementDemo,
                    setRoleStatuses,
                    setSelectedSeat,
                } = await createOfficeLayout(
                    app.ticker,
                    (seatId) => {
                        if (!viewport?.didDrag()) onSeatSelectRef.current(seatId)
                    },
                    (hover) => {
                        if (disposed) return
                        app.render()
                        setHoveredSeat(viewport?.didDrag() ? null : hover)
                    },
                )
                if (disposed) {
                    office.destroy({ children: true })
                    return
                }

                app.stage.addChild(office)
                host?.appendChild(app.canvas)

                viewport = bindOfficeViewport(app, office, (nextScale) => {
                    if (!disposed) setZoomScale(nextScale)
                })
                viewportRef.current = viewport

                app.render()
                onOfficeReadyRef.current({
                    seatOptions,
                    applySeatAssignments: (assignments) => {
                        if (disposed) return seatOptions

                        const options = applySeatAssignments(assignments)
                        app.render()
                        return options
                    },
                    playMovementDemo: playMovementDemo && (() => {
                        if (!disposed) playMovementDemo()
                    }),
                    setRoleStatuses: (statuses) => {
                        if (disposed) return
                        setRoleStatuses(statuses)
                        app.render()
                    },
                    setSelectedSeat: (seatId) => {
                        if (disposed) return
                        setSelectedSeat(seatId)
                        app.render()
                    },
                })
            } catch (error) {
                if (disposed) return

                disposeViewport()

                if (initialized) {
                    app.destroy({ removeView: true }, { children: true })
                    initialized = false
                }

                console.error('오피스 좌석을 불러오지 못했습니다.', error)
                setLoadFailed(true)
            }
        }

        void mountCanvas()

        return () => {
            disposed = true
            disposeViewport()
            if (initialized) {
                app.destroy({ removeView: true }, { children: true })
            }
        }
    }, [])

    const clampedLeft = hoveredSeat
        ? Math.max(14, Math.min(86, hoveredSeat.xRatio * 100))
        : 50
    const clampedTop = hoveredSeat
        ? Math.max(4, Math.min(92, hoveredSeat.yRatio * 100))
        : 50
    const placeBelow = hoveredSeat !== null && hoveredSeat.yRatio < 0.2
    const hoverStatusInfo = hoveredSeat ? seatStatusBadge[hoveredSeat.status] : null
    const zoomPercent = Math.round(zoomScale * 100)
    const assetBase = `${import.meta.env.BASE_URL}assets/custom/`

    return (
        <div className="office-canvas-wrapper">
            <div
                className="office-canvas-stage"
                onPointerLeave={() => setHoveredSeat(null)}
                onPointerDown={() => setHoveredSeat(null)}
            >
                <div className="office-canvas" ref={hostRef} aria-hidden="true" />

                {hoveredSeat && hoverStatusInfo && (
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
                )}

                {!loadFailed && legendOpen && (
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
                )}

                {!loadFailed && (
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
                            onClick={() => viewportRef.current?.zoomOut()}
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
                            onClick={() => viewportRef.current?.zoomIn()}
                        >
                            +
                        </button>
                        <span className="office-hud-divider" aria-hidden="true" />
                        <button
                            type="button"
                            className="office-hud-btn"
                            onClick={() => viewportRef.current?.reset()}
                        >
                            전체 보기
                        </button>
                        <button
                            type="button"
                            className="office-hud-btn"
                            aria-expanded={legendOpen}
                            aria-controls="office-legend-popover"
                            onClick={() => setLegendOpen((open) => !open)}
                        >
                            범례
                        </button>
                    </div>
                )}
            </div>

            {loadFailed && <p role="status">오피스 화면을 불러오지 못했습니다.</p>}
        </div>
    )
}
