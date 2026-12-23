import type { PointData, Rectangle } from 'pixi.js'

import type { OfficeFacing } from './officeSeat'


/**
 * 시작점에서 각 경유점을 순서대로 잇는 직선 경로를 검사
 *
 * @param start         오피스 좌표계에서 캐릭터의 시작 위치
 * @param waypoints     같은 좌표계의 경유점 목록으로, 검사 순서대로 전달
 * @param floorBounds   캐릭터가 이동할 수 있는 바닥 영역
 * @param walls         이동을 막는 벽 영역 목록
 *
 * @returns             검사한 지점이 모두 바닥 안에 있고 벽 밖에 있으면 true, 아니면 false
 */
export function canWalkPath(
    start: PointData,
    waypoints: readonly PointData[],
    floorBounds: Rectangle,
    walls: readonly Rectangle[],
) {
    let from = start

    for (const to of waypoints) {
        const dx = to.x - from.x
        const dy = to.y - from.y
        // 경유점 사이에 놓인 벽도 감지할 수 있도록 약 1px 간격으로 검사
        const samples = Math.max(1, Math.ceil(Math.hypot(dx, dy)))

        for (let index = 0; index <= samples; index++) {
            const progress = index / samples
            const x = from.x + dx * progress
            const y = from.y + dy * progress

            if (!floorBounds.contains(x, y) || walls.some((wall) => wall.contains(x, y))) {
                return false
            }
        }

        from = to
    }

    return true
}


interface PathNode {
    point: PointData
    cost: number
    estimate: number
    previous?: PathNode
}


/**
 * 두 좌표 사이를 직선 또는 1회 직각 꺾임(L자)으로 장애물 없이 연결 가능한지 검사
 *
 * @param from 시작 발 위치(px)
 * @param to 도착 발 위치(px)
 * @param floorBounds 이동 가능한 오피스 바닥 사각형
 * @param walls 벽·가구·소품 충돌 영역 목록
 * @returns 연결 가능한 경유점 목록 또는 차단 시 null
 */
function connectOrthogonally(
    from: PointData,
    to: PointData,
    floorBounds: Rectangle,
    walls: readonly Rectangle[],
): PointData[] | null {
    if (from.x === to.x || from.y === to.y) {
        return canWalkPath(from, [to], floorBounds, walls) ? [to] : null
    }

    const corners = [
        { x: from.x, y: to.y },
        { x: to.x, y: from.y },
    ]

    for (const corner of corners) {
        const path = [corner, to]
        if (canWalkPath(from, path, floorBounds, walls)) return path
    }

    return null
}


/**
 * 8px 반타일 격자 A* 탐색으로 시작 발 위치에서 목적지까지 장애물을 우회하는 직교 경유점 계산
 * 탐색 결과에 목적지를 포함해 직교 단축(simplification)을 적용하며 도달 불가 시 null 반환
 *
 * @param start 오피스 좌표계 시작 발 위치(px)
 * @param goal 오피스 좌표계 목적지 발 위치(px)
 * @param floorBounds 이동 가능한 바닥 영역 사각형
 * @param walls 벽·가구·소품 충돌 영역 목록
 * @returns 단순화된 이동 경유점 목록 또는 경로 미존재 시 null
 */
export function findOfficePath(
    start: PointData,
    goal: PointData,
    floorBounds: Rectangle,
    walls: readonly Rectangle[],
): PointData[] | null {
    const direct = connectOrthogonally(start, goal, floorBounds, walls)
    if (direct) return direct

    const gridSize = 8
    const directions = [[8, 0], [-8, 0], [0, 8], [0, -8]] as const
    const keyOf = ({ x, y }: PointData) => `${x},${y}`
    const distanceToGoal = ({ x, y }: PointData) => Math.hypot(goal.x - x, goal.y - y)
    const bestCost = new Map<string, number>([[keyOf(start), 0]])
    const open: PathNode[] = [
        { point: start, cost: 0, estimate: distanceToGoal(start) },
    ]

    while (open.length > 0) {
        // 지금까지 이동한 거리와 목적지까지의 예상 거리가 가장 작은 점부터 확인
        open.sort((a, b) => b.estimate - a.estimate)

        const current = open.pop()

        if (!current) break
        if (current.cost !== bestCost.get(keyOf(current.point))) continue

        const goalPath = distanceToGoal(current.point) <= gridSize
            ? connectOrthogonally(current.point, goal, floorBounds, walls)
            : null

        if (goalPath) {
            const points: PointData[] = []

            for (let node = current; node.previous; node = node.previous) {
                points.push(node.point)
            }

            points.reverse()
            points.push(...goalPath)

            // A* 격자 경로를 직교 선분 단축으로 단순화해 불필요한 경유점 제거
            const simplified: PointData[] = []
            let from = start

            for (let index = 0; index < points.length;) {
                let farthest = points.length - 1
                let shortcut = connectOrthogonally(from, points[farthest], floorBounds, walls)

                while (!shortcut && farthest > index) {
                    farthest--
                    shortcut = connectOrthogonally(from, points[farthest], floorBounds, walls)
                }

                if (!shortcut) return null

                simplified.push(...shortcut)
                from = points[farthest]
                index = farthest + 1
            }

            return simplified
        }

        for (const [dx, dy] of directions) {
            const next = { x: current.point.x + dx, y: current.point.y + dy }
            const key = keyOf(next)
            const cost = current.cost + gridSize

            if (cost >= (bestCost.get(key) ?? Infinity)) continue
            if (!canWalkPath(current.point, [next], floorBounds, walls)) continue

            bestCost.set(key, cost)

            open.push({
                point: next,
                cost,
                estimate: cost + distanceToGoal(next),
                previous: current,
            })
        }
    }

    return null
}


interface OfficeMovementWaypoint extends PointData {
    facing: OfficeFacing
}


/**
 * 16×32 캐릭터의 발 위치로 구간별 충돌 경로를 탐색한 후 스프라이트 좌표와 시선 방향 반환
 *
 * @param start 캐릭터 스프라이트 좌상단의 시작 좌표
 * @param requestedWaypoints 순서대로 지나갈 스프라이트 좌상단 목표 좌표
 * @param floorBounds 이동 가능 바닥 영역
 * @param blockedBounds 벽·가구·소품의 충돌 영역
 * @returns 이동 경유점 및 방향 목록 또는 도달할 수 없는 경우 null
 */
export function planOfficeMovement(
    start: PointData,
    requestedWaypoints: readonly PointData[],
    floorBounds: Rectangle,
    blockedBounds: readonly Rectangle[],
): OfficeMovementWaypoint[] | null {
    const footOffsetX = 8
    const footOffsetY = 30
    const waypoints: OfficeMovementWaypoint[] = []
    let from = { x: start.x + footOffsetX, y: start.y + footOffsetY }

    for (const point of requestedWaypoints) {
        const path = findOfficePath(
            from, { x: point.x + footOffsetX, y: point.y + footOffsetY }, floorBounds, blockedBounds,
        )
        if (!path) return null

        for (const next of path) {
            const dx = next.x - from.x
            const dy = next.y - from.y
            if (dx === 0 && dy === 0) continue

            const facing: OfficeFacing = Math.abs(dx) > Math.abs(dy)
                ? (dx < 0 ? 'left' : 'right')
                : (dy < 0 ? 'up' : 'down')
            waypoints.push({ x: next.x - footOffsetX, y: next.y - footOffsetY, facing })
            from = next
        }
    }

    return waypoints
}
