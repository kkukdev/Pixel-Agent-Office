import type { Application, Container } from 'pixi.js'


type ViewPoint = {
    x: number
    y: number
}


export const OFFICE_MIN_ZOOM = 1
export const OFFICE_MAX_ZOOM = 2.5
const WHEEL_ZOOM_STEP = 1.12
const BUTTON_ZOOM_STEP = 1.25
const DRAG_THRESHOLD = 6


/**
 * PixiJS 오피스 컨테이너에 휠 확대·핀치 줌·포인터 팬 드래그와 버튼용 뷰포트 제어 핸들 바인딩
 *
 * @param app PixiJS Application 인스턴스
 * @param office 확대·이동 대상 오피스 루트 컨테이너
 * @param onScaleChange 배율 변경 시 호출되는 콜백
 * @returns 드래그 판별·현재 배율 조회·확대/축소/초기화 및 리스너 해제 핸들
 */
export function bindOfficeViewport(
    app: Application,
    office: Container,
    onScaleChange?: (scale: number) => void,
) {
    const canvas = app.canvas
    const listeners = new AbortController()
    const { signal } = listeners
    const pointers = new Map<number, ViewPoint>()

    let dragStart: ViewPoint | undefined
    let didDrag = false

    /** 현재 CSS 크기 기준으로 좌표 변환. 숨겨진 탭의 0 크기 캔버스는 입력 생략 */
    function toScreenPoint(event: MouseEvent): ViewPoint | null {
        const bounds = canvas.getBoundingClientRect()
        if (bounds.width === 0 || bounds.height === 0) return null

        return {
            x: (event.clientX - bounds.left) * app.screen.width / bounds.width,
            y: (event.clientY - bounds.top) * app.screen.height / bounds.height,
        }
    }

    /** 장면을 화면 범위에 고정하고 실제 배율 변경만 HUD에 알림 */
    function applyView(scale: number, x: number, y: number) {
        if (signal.aborted) return
        const clampedScale = Math.max(OFFICE_MIN_ZOOM, Math.min(OFFICE_MAX_ZOOM, scale))
        const minX = app.screen.width * (1 - clampedScale)
        const minY = app.screen.height * (1 - clampedScale)
        const previousScale = office.scale.x

        office.scale.set(clampedScale)
        office.position.set(
            Math.max(minX, Math.min(0, x)),
            Math.max(minY, Math.min(0, y)),
        )

        app.render()

        if (Math.abs(clampedScale - previousScale) > 0.0005) {
            onScaleChange?.(clampedScale)
        }
    }

    /** 확대 전 기준점 아래 지도 위치를 확대 후 기준점에 고정 */
    function zoomAt(scale: number, before: ViewPoint, after = before) {
        const nextScale = Math.max(OFFICE_MIN_ZOOM, Math.min(OFFICE_MAX_ZOOM, scale))
        const ratio = nextScale / office.scale.x

        applyView(
            nextScale,
            after.x - (before.x - office.x) * ratio,
            after.y - (before.y - office.y) * ratio,
        )
    }

    /** HUD 버튼 조작은 화면 가운데를 기준으로 배율 변경 */
    function zoomByFactor(factor: number) {
        if (signal.aborted) return
        const center = {
            x: app.screen.width / 2,
            y: app.screen.height / 2,
        }
        zoomAt(office.scale.x * factor, center)
    }

    /** 휠 방향에 따른 포인터 기준 확대·축소 */
    function onWheel(event: WheelEvent) {
        if (event.deltaY === 0) return
        const point = toScreenPoint(event)
        if (!point) return

        event.preventDefault()

        const factor = event.deltaY < 0 ? WHEEL_ZOOM_STEP : 1 / WHEEL_ZOOM_STEP
        zoomAt(office.scale.x * factor, point)
    }

    /** 최대 두 포인터를 등록하고 드래그 또는 핀치 시작 상태 저장 */
    function onPointerDown(event: PointerEvent) {
        if (event.button !== 0 || pointers.size >= 2) return

        const point = toScreenPoint(event)
        if (!point) return

        if (pointers.size === 0) {
            dragStart = point
            didDrag = false
        }

        pointers.set(event.pointerId, point)
        canvas.setPointerCapture(event.pointerId)

        if (pointers.size === 2) didDrag = true
    }

    /** 포인터 수에 따라 드래그 이동 또는 핀치 배율 적용 */
    function onPointerMove(event: PointerEvent) {
        const previous = pointers.get(event.pointerId)
        if (!previous) return

        const point = toScreenPoint(event)
        if (!point) return
        pointers.set(event.pointerId, point)

        // 두 손가락 핀치 제스처 시 중점 기준 동시 확대·이동 처리
        if (pointers.size === 2) {
            const other = [...pointers.entries()].find(([id]) => id !== event.pointerId)?.[1]
            if (!other) return

            const previousDistance = Math.hypot(previous.x - other.x, previous.y - other.y)
            const distance = Math.hypot(point.x - other.x, point.y - other.y)
            if (previousDistance === 0) return

            zoomAt(
                office.scale.x * distance / previousDistance,
                { x: (previous.x + other.x) / 2, y: (previous.y + other.y) / 2 },
                { x: (point.x + other.x) / 2, y: (point.y + other.y) / 2 },
            )
            return
        }

        let from = previous

        if (!didDrag && dragStart) {
            const distance = Math.hypot(point.x - dragStart.x, point.y - dragStart.y)
            if (distance < DRAG_THRESHOLD) return

            didDrag = true
            from = dragStart
        }

        applyView(office.scale.x, office.x + point.x - from.x, office.y + point.y - from.y)
    }

    /** 완료·취소·캡처 해제된 포인터 제거 */
    function onPointerEnd(event: PointerEvent) {
        pointers.delete(event.pointerId)
    }

    /** 포인터 구독을 먼저 해제하고 캡처 및 제스처 상태를 한 번만 정리 */
    function destroy() {
        if (signal.aborted) return
        listeners.abort()
        for (const pointerId of pointers.keys()) {
            if (canvas.hasPointerCapture(pointerId)) canvas.releasePointerCapture(pointerId)
        }
        pointers.clear()
        dragStart = undefined
        didDrag = false
    }

    canvas.addEventListener('wheel', onWheel, { passive: false, signal })
    canvas.addEventListener('pointerdown', onPointerDown, { signal })
    canvas.addEventListener('pointermove', onPointerMove, { signal })
    canvas.addEventListener('pointerup', onPointerEnd, { signal })
    canvas.addEventListener('pointercancel', onPointerEnd, { signal })
    canvas.addEventListener('lostpointercapture', onPointerEnd, { signal })

    return {
        didDrag: () => didDrag,
        getScale: () => office.scale.x,
        zoomIn: () => zoomByFactor(BUTTON_ZOOM_STEP),
        zoomOut: () => zoomByFactor(1 / BUTTON_ZOOM_STEP),
        reset: () => applyView(OFFICE_MIN_ZOOM, 0, 0),
        destroy,
    }
}
