import { useEffect, useRef, useState } from 'react'

import { OFFICE_MIN_ZOOM } from './bindOfficeViewport'
import { mountOfficeCanvas, type OfficeViewportHandle } from './mountOfficeCanvas'
import { OfficeLegendPopover, OfficeSeatTooltip, OfficeViewportHud } from './OfficeCanvasHud'
import type { OfficeControls } from '../../engine/world/createOfficeLayout'
import type { OfficeSeatHover } from '../../engine/world/officeSeat'
import './OfficeCanvas.css'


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
    const viewportRef = useRef<OfficeViewportHandle | null>(null)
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
        /** 범례가 열린 동안 Escape로 닫기 처리 */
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

        const dispose = mountOfficeCanvas(host, {
            onSeatSelect: (seatId) => onSeatSelectRef.current(seatId),
            onSeatHover: setHoveredSeat,
            onScaleChange: setZoomScale,
            onReady: (controls, viewport) => {
                viewportRef.current = viewport
                onOfficeReadyRef.current(controls)
            },
            onError: () => setLoadFailed(true),
        })

        return () => {
            viewportRef.current = null
            dispose()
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
