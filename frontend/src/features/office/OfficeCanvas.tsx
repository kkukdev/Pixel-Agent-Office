import { Application } from 'pixi.js'
import { useEffect, useRef, useState } from 'react'

import { bindOfficeViewport, OFFICE_MIN_ZOOM } from './bindOfficeViewport'
import { OfficeLegendPopover, OfficeSeatTooltip, OfficeViewportHud } from './OfficeCanvasHud'
import { createOfficeLayout, OFFICE_MAP_SIZE } from '../../engine/world/createOfficeLayout'
import type { OfficeControls } from '../../engine/world/createOfficeLayout'
import type { OfficeSeatHover } from '../../engine/world/officeSeat'
import { classifyClientError, logClientEvent } from '../../shared/log/clientLog'
import './OfficeCanvas.css'


type ViewportHandle = ReturnType<typeof bindOfficeViewport>


/**
 * PixiJS 오피스 캔버스 마운트·뷰포트 바인딩 및 HUD 오버레이 조립 컴포넌트
 *
 * @param props 좌석 선택 콜백 및 오피스 제어 핸들 준비 콜백
 * @returns 오피스 캔버스 스테이지와 HUD 요소
 */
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
        let disposeSeatAnimations: (() => void) | undefined

        /** 뷰포트 입력 구독을 해제하고 현재 뷰포트 핸들 초기화 */
        function disposeViewport() {
            viewport?.destroy()
            viewport = undefined
            viewportRef.current = null
        }

        /** Pixi 초기화와 장면 준비 후 실제 렌더링을 수행하는 제어 핸들 전달 */
        async function mountCanvas() {
            const startedAt = performance.now()
            try {
                await app.init({
                    ...OFFICE_MAP_SIZE,
                    backgroundColor: 0x121a22,
                    // 필요할 때만 렌더링하고 실행 중 애니메이션이 있을 때만 ticker 활성화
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
                    disposeSeatAnimations: releaseSeatAnimations,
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

                disposeSeatAnimations = releaseSeatAnimations
                app.stage.addChild(office)
                host?.appendChild(app.canvas)

                viewport = bindOfficeViewport(app, office, (nextScale) => {
                    if (!disposed) setZoomScale(nextScale)
                })
                viewportRef.current = viewport

                app.render()
                logClientEvent('office_canvas_ready', {
                    area: 'office',
                    seatCount: seatOptions.length,
                    status: 'ready',
                    elapsedMs: Math.round(performance.now() - startedAt),
                })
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
                    disposeSeatAnimations?.()
                    app.destroy({ removeView: true }, { children: true })
                    initialized = false
                }

                logClientEvent(
                    'office_canvas_init_failed',
                    {
                        area: 'office',
                        elapsedMs: Math.round(performance.now() - startedAt),
                        errorCode: classifyClientError(error),
                    },
                    'error',
                )
                setLoadFailed(true)
            }
        }

        void mountCanvas()

        return () => {
            disposed = true
            disposeViewport()
            if (initialized) {
                // Application.destroy가 장면보다 Ticker를 먼저 파괴하므로 좌석 콜백 선해제
                disposeSeatAnimations?.()
                app.destroy({ removeView: true }, { children: true })
            }
        }
    }, [])

    return (
        <div className="office-canvas-wrapper">
            <div
                className="office-canvas-stage"
                onPointerLeave={() => setHoveredSeat(null)}
                onPointerDown={() => setHoveredSeat(null)}
            >
                <div className="office-canvas" ref={hostRef} aria-hidden="true" />

                {hoveredSeat && <OfficeSeatTooltip hoveredSeat={hoveredSeat} />}

                {!loadFailed && legendOpen && <OfficeLegendPopover />}

                {!loadFailed && (
                    <OfficeViewportHud
                        zoomScale={zoomScale}
                        legendOpen={legendOpen}
                        onZoomOut={() => viewportRef.current?.zoomOut()}
                        onZoomIn={() => viewportRef.current?.zoomIn()}
                        onReset={() => viewportRef.current?.reset()}
                        onToggleLegend={() => setLegendOpen((open) => !open)}
                    />
                )}
            </div>

            {loadFailed && <p role="status">오피스 화면을 불러오지 못했습니다.</p>}
        </div>
    )
}
