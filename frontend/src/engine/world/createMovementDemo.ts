import type { Container, Rectangle, Ticker } from 'pixi.js'

import { findOfficePath } from './officeNavigation'
import type { OfficeSeatEntry } from './officeSeatController'
import type { OfficeFacing } from './officeSeat'


// 16×32 스프라이트 좌상단 기준(발 위치 = x + 8, y + 30)
const AISLE_TOP = { x: 186, y: 38 }
const OWNER_DOORWAY = { x: 152, y: 144 }
const OWNER_ROOM_TARGET = { x: 118, y: 38 }
const WALK_COLUMNS = [0, 1, 2, 1] as const
const WALK_SPEED_PX_PER_SEC = 76


/**
 * 중앙 상단 PM 좌석 캐릭터의 대표실 왕복 A* 경로 이동 시연 콜백 생성
 *
 * @param options 대상 좌석 엔트리, 이동 레이어, 바닥/장애물 충돌 영역, Ticker 및 상태 동기화 콜백
 * @returns 이동 시연 실행 함수
 */
export function createMovementDemo({
    seatEntry,
    movingCharacters,
    floorBounds,
    blockedBounds,
    ticker,
    isDemoMoving,
    setDemoMoving,
    getLastActivityTick,
}: {
    seatEntry: OfficeSeatEntry
    movingCharacters: Container
    floorBounds: Rectangle
    blockedBounds: readonly Rectangle[]
    ticker: Ticker
    isDemoMoving: () => boolean
    setDemoMoving: (moving: boolean) => void
    getLastActivityTick: () => number
}): () => void {
    const { sprite: character, setPose, setActivity } = seatEntry.character
    const { occupantLayer } = seatEntry.seat

    return () => {
        if (isDemoMoving() || !character.visible) return

        const returningToSeat = character.parent === movingCharacters
        const seatPosition = movingCharacters.toLocal({ x: 0, y: 0 }, occupantLayer)
        const seatTarget = { x: seatPosition.x, y: seatPosition.y }

        const requestedWaypoints = returningToSeat
            ? [OWNER_DOORWAY, AISLE_TOP, seatTarget]
            : [AISLE_TOP, OWNER_DOORWAY, OWNER_ROOM_TARGET]

        const start = returningToSeat ? character.position : seatPosition
        const toFootPoint = ({ x, y }: { x: number; y: number }) => ({
            x: x + 8,
            y: y + 30,
        })

        const waypoints: { x: number; y: number; facing: OfficeFacing }[] = []
        let from = toFootPoint(start)

        for (const requestedPoint of requestedWaypoints) {
            const goal = toFootPoint(requestedPoint)
            const path = findOfficePath(from, goal, floorBounds, blockedBounds)

            if (!path) return

            for (const point of path) {
                const dx = point.x - from.x
                const dy = point.y - from.y

                if (dx === 0 && dy === 0) continue

                const facing: OfficeFacing = Math.abs(dx) > Math.abs(dy)
                    ? (dx < 0 ? 'left' : 'right')
                    : (dy < 0 ? 'up' : 'down')

                waypoints.push({ x: point.x - 8, y: point.y - 30, facing })
                from = point
            }
        }

        if (waypoints.length === 0) return

        if (!returningToSeat) {
            movingCharacters.reparentChild(character)
        }

        let waypointIndex = 0
        let walkElapsedMs = 0

        const updateMovement = (frame: Ticker) => {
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
                        setActivity(
                            seatEntry.activity,
                            Math.max(0, getLastActivityTick()) + seatEntry.phaseOffset,
                        )
                    } else {
                        setPose(target.facing)
                    }

                    ticker.remove(updateMovement)
                    setDemoMoving(false)
                }
                return
            }

            character.x += dx / distance * step
            character.y += dy / distance * step
        }

        ticker.add(updateMovement)
        setDemoMoving(true)
    }
}
