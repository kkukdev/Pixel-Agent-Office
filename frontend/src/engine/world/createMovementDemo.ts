import type { Container, Rectangle, Ticker } from 'pixi.js'

import type { createOfficeCharacter } from './createOfficeCharacter'
import { planOfficeMovement } from './officeNavigation'


// 16×32 스프라이트 좌상단 기준(발 위치 = x + 8, y + 30)
const AISLE_TOP = { x: 186, y: 38 }
const OWNER_DOORWAY = { x: 152, y: 144 }
const OWNER_ROOM_TARGET = { x: 118, y: 38 }
const WALK_COLUMNS = [0, 1, 2, 1] as const
const WALK_SPEED_PX_PER_SEC = 76


/**
 * 중앙 상단 PM 좌석 캐릭터의 대표실 왕복 A* 경로 이동 시연 콜백 생성
 *
 * @param options 대상 캐릭터, 좌석·이동 레이어, 충돌 영역, Ticker 및 복귀 콜백
 * @returns 이동 시연 실행과 장면 해제 시 진행 중인 이동 취소
 */
export function createMovementDemo({
    character: { sprite: character, setPose },
    occupantLayer,
    movingCharacters,
    floorBounds,
    blockedBounds,
    ticker,
    onMovingChange,
    restoreSeatedActivity,
}: {
    character: ReturnType<typeof createOfficeCharacter>
    occupantLayer: Container
    movingCharacters: Container
    floorBounds: Rectangle
    blockedBounds: readonly Rectangle[]
    ticker: Ticker
    onMovingChange: (moving: boolean) => void
    restoreSeatedActivity: () => void
}) {
    let activeMovement: ((frame: Ticker) => void) | null = null

    /** 이동 완료 또는 장면 해제 시 시연 프레임 콜백 해제 */
    function stopMovement() {
        if (!activeMovement) return
        ticker.remove(activeMovement)
        activeMovement = null
    }

    /** 현재 위치에 따라 대표실 또는 좌석까지의 이동 시작 */
    function play() {
        if (activeMovement || !character.visible) return

        const returningToSeat = character.parent === movingCharacters
        const seatPosition = movingCharacters.toLocal({ x: 0, y: 0 }, occupantLayer)
        const seatTarget = { x: seatPosition.x, y: seatPosition.y }

        const requestedWaypoints = returningToSeat
            ? [OWNER_DOORWAY, AISLE_TOP, seatTarget]
            : [AISLE_TOP, OWNER_DOORWAY, OWNER_ROOM_TARGET]

        const start = returningToSeat ? character.position : seatPosition
        const path = planOfficeMovement(start, requestedWaypoints, floorBounds, blockedBounds)
        if (!path?.length) return
        const waypoints = path

        if (!returningToSeat) {
            movingCharacters.reparentChild(character)
        }

        let waypointIndex = 0
        let walkElapsedMs = 0

        /** 이동 속도·걷기 프레임 적용 및 마지막 경유점에서 좌석 포즈 복원 */
        function updateMovement(frame: Ticker) {
            const target = waypoints[waypointIndex]
            const dx = target.x - character.x
            const dy = target.y - character.y
            const distance = Math.hypot(dx, dy)
            const step = WALK_SPEED_PX_PER_SEC * frame.deltaMS / 1000

            walkElapsedMs += frame.deltaMS

            const walkIndex = Math.floor(walkElapsedMs / 120) % WALK_COLUMNS.length
            setPose(target.facing, WALK_COLUMNS[walkIndex])

            if (distance <= step) {
                character.position.set(target.x, target.y)
                waypointIndex++

                if (waypointIndex === waypoints.length) {
                    if (returningToSeat) {
                        occupantLayer.addChild(character)
                        character.position.set(0, 0)
                        restoreSeatedActivity()
                    } else {
                        setPose(target.facing)
                    }

                    stopMovement()
                    onMovingChange(false)
                }
                return
            }

            character.x += dx / distance * step
            character.y += dy / distance * step
        }

        activeMovement = updateMovement
        ticker.add(updateMovement)
        onMovingChange(true)
    }

    return { play, dispose: stopMovement }
}
