/** 오피스 업무 좌석·회의 테이블의 배치 위치와 이동 충돌 범위 */

import { OFFICE_UPPER_CENTER_SEAT_ID } from './officeSeat'


export interface WorkstationPlacement {
    id: string
    label: string
    x: number
    y: number
    width: number
    height: number
    facing: 'down' | 'up'
}

type CollisionBounds = readonly [x: number, y: number, width: number, height: number]

/** 마주 보는 책상 묶음에 적용할 충돌 사각형. PM 좌석은 발 위치에서 출발할 수 있도록 제외 */
const workstationCollisionBounds: CollisionBounds[] = []


// --------------------------------------------------------------------------
// 1. 중앙 업무 공간 (x: 160..416, y: 28..356) — 총 11석
// --------------------------------------------------------------------------
const centralWorkstations: WorkstationPlacement[] = []
const deskWidth = 54
const deskHeight = 34
const leftColX = 212
const rightColX = 310

// PM 단독석 (중앙 상단 가운데 — 의자 뒤 발 위치에서 자연스럽게 이탈할 수 있도록 충돌 제외)
centralWorkstations.push({
    id: OFFICE_UPPER_CENTER_SEAT_ID,
    label: '중앙 위쪽 맨 위 가운데',
    x: 261,
    y: 44,
    width: deskWidth,
    height: deskHeight,
    facing: 'down',
})

// 중앙 위쪽 4석 (Planner 2석 + Researcher 2석, 마주 보는 2행 클러스터)
for (const [side, x] of [
    ['left', leftColX],
    ['right', rightColX],
] as const) {
    const sideLabel = side === 'left' ? '왼쪽' : '오른쪽'

    centralWorkstations.push({
        id: `office-upper-row-1-${side}`,
        label: `중앙 위 1행 ${sideLabel}`,
        x,
        y: 100,
        width: deskWidth,
        height: deskHeight,
        facing: 'down',
    })

    centralWorkstations.push({
        id: `office-upper-row-2-${side}`,
        label: `중앙 위 2행 ${sideLabel}`,
        x,
        y: 116,
        width: deskWidth,
        height: deskHeight,
        facing: 'up',
    })

    workstationCollisionBounds.push([x, 102, deskWidth, 46])
}

// 중앙 아래쪽 6석 (Developer 6석, 쇼룸 출입구 앞 통로 여유 확보)
for (const [side, x] of [
    ['left', leftColX],
    ['right', rightColX],
] as const) {
    const sideLabel = side === 'left' ? '왼쪽' : '오른쪽'

    centralWorkstations.push({
        id: `office-lower-row-1-${side}`,
        label: `중앙 아래 1행 ${sideLabel}`,
        x,
        y: 202,
        width: deskWidth,
        height: deskHeight,
        facing: 'down',
    })

    centralWorkstations.push({
        id: `office-lower-row-2-${side}`,
        label: `중앙 아래 2행 ${sideLabel}`,
        x,
        y: 218,
        width: deskWidth,
        height: deskHeight,
        facing: 'up',
    })

    centralWorkstations.push({
        id: `office-lower-row-3-${side}`,
        label: `중앙 아래 3행 ${sideLabel}`,
        x,
        y: 294,
        width: deskWidth,
        height: deskHeight,
        facing: 'down',
    })

    workstationCollisionBounds.push([x, 204, deskWidth, 46])
    workstationCollisionBounds.push([x, 296, deskWidth, deskHeight - 4])
}

// --------------------------------------------------------------------------
// 2. 프로젝트실 (x: 16..160, y: 208..436) — QA 2석 + Editor 2석
// --------------------------------------------------------------------------
const projectWorkstations: WorkstationPlacement[] = []
const projectDeskWidth = 50
const projectDeskHeight = 32

for (const [column, x] of [34, 92].entries()) {
    const columnKey = column === 0 ? 'left' : 'right'
    const columnLabel = column === 0 ? '왼쪽' : '오른쪽'

    projectWorkstations.push({
        id: `project-room-top-${columnKey}`,
        label: `프로젝트실 ${columnLabel} 위`,
        x,
        y: 292,
        width: projectDeskWidth,
        height: projectDeskHeight,
        facing: 'down',
    })

    projectWorkstations.push({
        id: `project-room-bottom-${columnKey}`,
        label: `프로젝트실 ${columnLabel} 아래`,
        x,
        y: 308,
        width: projectDeskWidth,
        height: projectDeskHeight,
        facing: 'up',
    })

    workstationCollisionBounds.push([x, 294, projectDeskWidth, 44])
}


export const CENTRAL_WORKSTATIONS: readonly WorkstationPlacement[] = centralWorkstations
export const PROJECT_WORKSTATIONS: readonly WorkstationPlacement[] = projectWorkstations
export const WORKSTATION_COLLISION_BOUNDS: readonly CollisionBounds[] = workstationCollisionBounds


const meetingHalfWidth = 24

/** 회의 테이블의 위치·크기와 의자 간격 및 이동 충돌 영역 */
export const MEETING_TABLE_PLACEMENT = {
    x: 464,
    y: 72,
    halfTableWidth: meetingHalfWidth,
    segmentHeight: 56,
    segmentPitch: 40,
    rowCount: 2,
    headChairOffsetY: -6,
    sideChairOffsetsY: [16, 36],
    sideChairOffsetX: 14,
    collision: [456, 76, meetingHalfWidth * 2 + 16, 94],
} as const
