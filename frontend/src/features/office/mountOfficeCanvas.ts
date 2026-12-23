import { Application } from 'pixi.js'

import { createOfficeLayout, OFFICE_MAP_SIZE, type OfficeControls } from '../../engine/world/createOfficeLayout'
import type { OfficeSeatHover } from '../../engine/world/officeSeat'
import { classifyClientError, logClientEvent } from '../../shared/log/clientLog'
import { bindOfficeViewport } from './bindOfficeViewport'


export type OfficeViewportHandle = ReturnType<typeof bindOfficeViewport>

interface OfficeCanvasCallbacks {
    onSeatSelect: (seatId: string) => void
    onSeatHover: (hover: OfficeSeatHover | null) => void
    onScaleChange: (scale: number) => void
    onReady: (controls: OfficeControls, viewport: OfficeViewportHandle) => void
    onError: () => void
}


/** Pixi 렌더러·장면·뷰포트를 하나의 마운트 범위에 연결하고 범위 종료 함수 반환 */
export function mountOfficeCanvas(host: HTMLElement, callbacks: OfficeCanvasCallbacks): () => void {
    const app = new Application()
    const lifetime = new AbortController()
    const { signal } = lifetime
    let viewport: OfficeViewportHandle | undefined

    /** 입력과 장면 콜백을 먼저 끊고 준비된 Pixi 렌더러 해제 */
    function dispose() {
        lifetime.abort()
        viewport?.destroy()
        viewport = undefined
        if (app.renderer) app.destroy({ removeView: true }, { children: true })
    }

    /** 렌더러와 장면을 준비하고 활성 마운트에서만 캔버스·제어 핸들 전달 */
    async function initialize() {
        const startedAt = performance.now()
        try {
            await app.init({ ...OFFICE_MAP_SIZE, backgroundColor: 0x121a22, autoStart: false })
            if (signal.aborted) {
                // Pixi 렌더러 초기화는 취소할 수 없으므로 늦게 생성되면 즉시 해제
                dispose()
                return
            }

            const scene = await createOfficeLayout(
                app.ticker,
                (seatId) => {
                    if (!signal.aborted && !viewport?.didDrag()) callbacks.onSeatSelect(seatId)
                },
                (hover) => {
                    if (signal.aborted) return
                    app.render()
                    callbacks.onSeatHover(viewport?.didDrag() ? null : hover)
                },
                signal,
            )
            if (signal.aborted) {
                // 렌더러에 붙지 않은 장면은 Application.destroy로 정리되지 않음
                scene.office.destroy({ children: true })
                return
            }

            app.stage.addChild(scene.office)
            host.appendChild(app.canvas)
            viewport = bindOfficeViewport(app, scene.office, callbacks.onScaleChange)
            app.render()

            logClientEvent('office_canvas_ready', {
                area: 'office',
                seatCount: scene.seatOptions.length,
                status: 'ready',
                elapsedMs: Math.round(performance.now() - startedAt),
            })
            callbacks.onReady({
                seatOptions: scene.seatOptions,
                applySeatAssignments: (assignments) => {
                    if (signal.aborted) return scene.seatOptions

                    const options = scene.applySeatAssignments(assignments)
                    app.render()
                    return options
                },
                playMovementDemo: scene.playMovementDemo && (() => {
                    if (!signal.aborted) scene.playMovementDemo?.()
                }),
                setRoleStatuses: (statuses) => {
                    if (signal.aborted) return
                    scene.setRoleStatuses(statuses)
                    app.render()
                },
                setSelectedSeat: (seatId) => {
                    if (signal.aborted) return
                    scene.setSelectedSeat(seatId)
                    app.render()
                },
            }, viewport)
        } catch (error) {
            const cancelled = signal.aborted
            dispose()
            // 렌더러 생성 실패 시 Application.destroy 대신 미부착 루트만 해제
            if (app.stage && !app.renderer) app.stage.destroy({ children: true })
            if (cancelled) return

            logClientEvent('office_canvas_init_failed', {
                area: 'office',
                elapsedMs: Math.round(performance.now() - startedAt),
                errorCode: classifyClientError(error),
            }, 'error')
            callbacks.onError()
        }
    }

    void initialize()
    return dispose
}
