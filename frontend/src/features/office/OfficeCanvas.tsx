import { Application } from 'pixi.js'
import { useEffect, useRef, useState } from 'react'

import { bindOfficeViewport } from './bindOfficeViewport'
import { createOfficeLayout, OFFICE_MAP_SIZE } from '../../engine/world/createOfficeLayout'
import type { OfficeControls } from '../../engine/world/createOfficeLayout'
import type { OfficeSeatHover, OfficeSeatVisualStatus } from '../../engine/world/officeSeat'
import { Badge, Button, type BadgeTone } from '../../shared/ui'
import './OfficeCanvas.css'


const seatStatusBadge: Record<OfficeSeatVisualStatus, { label: string; tone: BadgeTone; pulse: boolean }> = {
  idle: { label: '대기', tone: 'neutral', pulse: false },
  queued: { label: '대기열', tone: 'warning', pulse: false },
  running: { label: '실행 중', tone: 'success', pulse: true },
  waiting_approval: { label: '승인 대기', tone: 'warning', pulse: true },
  failed: { label: '실패', tone: 'danger', pulse: false },
}


export function OfficeCanvas({
  onSeatSelect,
  onOfficeReady,
}: {
  onSeatSelect: (seatId: string) => void
  onOfficeReady: (controls: OfficeControls) => void
}) {
  const hostRef = useRef<HTMLDivElement>(null)
  const resetViewRef = useRef<(() => void) | null>(null)
  const onSeatSelectRef = useRef(onSeatSelect)
  const onOfficeReadyRef = useRef(onOfficeReady)
  const [loadFailed, setLoadFailed] = useState(false)
  const [hoveredSeat, setHoveredSeat] = useState<OfficeSeatHover | null>(null)

  useEffect(() => {
    onSeatSelectRef.current = onSeatSelect
    onOfficeReadyRef.current = onOfficeReady
  }, [onSeatSelect, onOfficeReady])

  useEffect(() => {
    const host = hostRef.current
    if (!host) return

    const app = new Application()

    let disposed = false
    let initialized = false
    let viewport: ReturnType<typeof bindOfficeViewport> | undefined

    function disposeViewport() {
      viewport?.destroy()
      viewport = undefined
      resetViewRef.current = null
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

        viewport = bindOfficeViewport(app, office)
        resetViewRef.current = viewport.reset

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

  return (
    <div className="office-canvas-wrapper">
      {!loadFailed && (
        <div className="office-canvas-toolbar">
          <Button variant="secondary" size="sm" onClick={() => resetViewRef.current?.()}>
            전체 보기
          </Button>
        </div>
      )}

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
      </div>

      {loadFailed && <p role="status">오피스 화면을 불러오지 못했습니다.</p>}
    </div>
  )
}
