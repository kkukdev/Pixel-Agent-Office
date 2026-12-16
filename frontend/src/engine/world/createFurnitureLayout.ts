import { Assets, Container, Graphics, Rectangle, Sprite, Texture } from 'pixi.js'

import { OFFICE_UPPER_CENTER_SEAT_ID, type OfficeSeat } from './officeSeat'


export interface OfficePcTextures {
    frontOff: Texture
    frontOn: readonly [Texture, Texture, Texture]
    back: Texture
}


/**
 * 회의실(x: 416..560, y: 28..232) 중앙 테이블과 9석 회의 의자 및 충돌 영역 생성
 *
 * @param deskSide 측면 책상 텍스처
 * @param meetingChairFront 상석 정면 의자 텍스처
 * @param meetingChairSide 좌우 측면 의자 텍스처
 * @returns 회의실 컨테이너 및 A* 회피용 충돌 사각형
 */
function createMeetingTableArea(
    deskSide: Texture,
    meetingChairFront: Texture,
    meetingChairSide: Texture,
) {
    const meetingArea = new Container()
    meetingArea.position.set(464, 72)

    const halfTableWidth = 24
    const segmentHeight = 56
    const segmentPitch = 40
    const tableWidth = halfTableWidth * 2

    const headChair = new Sprite(meetingChairFront)
    headChair.position.set((tableWidth - headChair.width) / 2, -6)
    meetingArea.addChild(headChair)

    for (let rowIndex = 0; rowIndex < 2; rowIndex++) {
        const rowY = rowIndex * segmentPitch

        const leftDesk = new Sprite(deskSide)
        leftDesk.width = halfTableWidth
        leftDesk.height = segmentHeight
        leftDesk.position.set(0, rowY)

        const rightDesk = new Sprite(deskSide)
        rightDesk.width = halfTableWidth
        rightDesk.height = segmentHeight
        rightDesk.scale.x *= -1
        rightDesk.position.set(tableWidth, rowY)

        meetingArea.addChild(leftDesk, rightDesk)

        for (const offsetY of [16, 36]) {
            const y = rowY + offsetY

            const leftChair = new Sprite(meetingChairSide)
            leftChair.position.set(-14, y)

            const rightChair = new Sprite(meetingChairSide)
            rightChair.scale.x = -1
            rightChair.position.set(tableWidth + 14, y)

            meetingArea.addChild(leftChair, rightChair)
        }
    }

    return {
        container: meetingArea,
        bounds: new Rectangle(456, 76, tableWidth + 16, 94),
    }
}


/**
 * 576×448(36×28 타일, 16px 격자) 컴팩트 오피스 맵의 15석 업무 가구(중앙 11석·프로젝트실 4석)와 회의실 테이블 배치
 *
 * @returns 가구 루트 컨테이너, 15석 좌석 제어 목록, 책상 충돌 영역 목록 및 PC 모니터 텍스처 묶음
 */
export async function createFurnitureLayout() {
    const base = `${import.meta.env.BASE_URL}assets/`

    const [
        deskFront,
        deskSide,
        pcFrontOff,
        pcFrontOn1,
        pcFrontOn2,
        pcFrontOn3,
        pcBack,
        chairFront,
        chairBack,
        meetingChairFront,
        meetingChairSide,
    ] = await Promise.all([
        Assets.load<Texture>(`${base}furniture/DESK/DESK_FRONT.png`),
        Assets.load<Texture>(`${base}furniture/DESK/DESK_SIDE.png`),
        Assets.load<Texture>(`${base}furniture/PC/PC_FRONT_OFF.png`),
        Assets.load<Texture>(`${base}furniture/PC/PC_FRONT_ON_1.png`),
        Assets.load<Texture>(`${base}furniture/PC/PC_FRONT_ON_2.png`),
        Assets.load<Texture>(`${base}furniture/PC/PC_FRONT_ON_3.png`),
        Assets.load<Texture>(`${base}furniture/PC/PC_BACK.png`),
        Assets.load<Texture>(`${base}furniture/WOODEN_CHAIR/WOODEN_CHAIR_FRONT.png`),
        Assets.load<Texture>(`${base}furniture/WOODEN_CHAIR/WOODEN_CHAIR_BACK.png`),
        Assets.load<Texture>(`${base}furniture/CUSHIONED_CHAIR/CUSHIONED_CHAIR_FRONT.png`),
        Assets.load<Texture>(`${base}furniture/CUSHIONED_CHAIR/CUSHIONED_CHAIR_SIDE.png`),
    ])

    for (const texture of [
        deskFront,
        deskSide,
        pcFrontOff,
        pcFrontOn1,
        pcFrontOn2,
        pcFrontOn3,
        pcBack,
        chairFront,
        chairBack,
        meetingChairFront,
        meetingChairSide,
    ]) {
        texture.source.scaleMode = 'nearest'
    }

    const pcTextures: OfficePcTextures = {
        frontOff: pcFrontOff,
        frontOn: [pcFrontOn1, pcFrontOn2, pcFrontOn3],
        back: pcBack,
    }

    const furniture = new Container()
    const seats: OfficeSeat[] = []
    const deskBounds: Rectangle[] = []

    // 단일 앞/뒤 방향 책상 + 모니터 + 의자 + 착석 레이어 생성
    function createWorkstationSeat(
        parent: Container,
        options: {
            id: string
            label: string
            x: number
            y: number
            width: number
            height: number
            facing: 'down' | 'up'
            addCollision?: boolean
        },
    ) {
        const { id, label, x, y, width, height, facing, addCollision = true } = options
        const centerX = x + width / 2

        const desk = new Sprite(deskFront)
        desk.width = width
        desk.height = height
        desk.position.set(x, y)

        const pc = new Sprite(facing === 'up' ? pcFrontOff : pcBack)
        pc.position.set(Math.round(centerX - pc.width / 2), y)

        // 뒤쪽을 보는 모니터(facing === 'down')의 실행 중 은은한 화면 반사광
        let screenGlow: Graphics | null = null
        if (facing === 'down') {
            screenGlow = new Graphics({ eventMode: 'none' })
            screenGlow.rect(pc.x + 2, pc.y + 6, 12, 3).fill({ color: 0x4ade80, alpha: 0.42 })
            screenGlow.rect(pc.x + 4, pc.y + 5, 8, 1).fill({ color: 0x8fb5d0, alpha: 0.7 })
            screenGlow.visible = false
        }

        const chair = new Sprite(facing === 'up' ? chairBack : chairFront)
        chair.position.set(
            Math.round(centerX - chair.width / 2),
            y + (facing === 'up' ? height - 10 : -14),
        )

        const occupantLayer = new Container()
        occupantLayer.position.set(chair.x, chair.y + (facing === 'up' ? -2 : 0))

        seats.push({
            id,
            label,
            facing,
            occupantLayer,
            pcSprite: pc,
            screenGlow,
        })

        if (facing === 'up') {
            parent.addChild(desk, pc, occupantLayer, chair)
        } else if (screenGlow) {
            parent.addChild(chair, occupantLayer, desk, screenGlow, pc)
        } else {
            parent.addChild(chair, occupantLayer, desk, pc)
        }

        if (addCollision) {
            deskBounds.push(new Rectangle(x, y + 4, width, height - 6))
        }
    }

    // --------------------------------------------------------------------------
    // 1. 중앙 업무 공간 (x: 160..416, y: 28..356) — 총 11석
    // --------------------------------------------------------------------------
    const centralOffice = new Container()
    const deskWidth = 54
    const deskHeight = 34
    const leftColX = 212
    const rightColX = 310

    // PM 단독석 (중앙 상단 가운데 — 의자 뒤 발 위치에서 자연스럽게 이탈할 수 있도록 충돌 제외)
    createWorkstationSeat(centralOffice, {
        id: OFFICE_UPPER_CENTER_SEAT_ID,
        label: '중앙 위쪽 맨 위 가운데',
        x: 261,
        y: 44,
        width: deskWidth,
        height: deskHeight,
        facing: 'down',
        addCollision: false,
    })

    // 중앙 위쪽 4석 (Planner 2석 + Researcher 2석, 마주 보는 2행 클러스터)
    for (const [side, x] of [
        ['left', leftColX],
        ['right', rightColX],
    ] as const) {
        const sideLabel = side === 'left' ? '왼쪽' : '오른쪽'

        createWorkstationSeat(centralOffice, {
            id: `office-upper-row-1-${side}`,
            label: `중앙 위 1행 ${sideLabel}`,
            x,
            y: 100,
            width: deskWidth,
            height: deskHeight,
            facing: 'down',
            addCollision: false,
        })

        createWorkstationSeat(centralOffice, {
            id: `office-upper-row-2-${side}`,
            label: `중앙 위 2행 ${sideLabel}`,
            x,
            y: 116,
            width: deskWidth,
            height: deskHeight,
            facing: 'up',
            addCollision: false,
        })

        deskBounds.push(new Rectangle(x, 102, deskWidth, 46))
    }

    // 중앙 아래쪽 6석 (Developer 6석, 쇼룸 출입구 앞 통로 여유 확보)
    for (const [side, x] of [
        ['left', leftColX],
        ['right', rightColX],
    ] as const) {
        const sideLabel = side === 'left' ? '왼쪽' : '오른쪽'

        createWorkstationSeat(centralOffice, {
            id: `office-lower-row-1-${side}`,
            label: `중앙 아래 1행 ${sideLabel}`,
            x,
            y: 202,
            width: deskWidth,
            height: deskHeight,
            facing: 'down',
            addCollision: false,
        })

        createWorkstationSeat(centralOffice, {
            id: `office-lower-row-2-${side}`,
            label: `중앙 아래 2행 ${sideLabel}`,
            x,
            y: 218,
            width: deskWidth,
            height: deskHeight,
            facing: 'up',
            addCollision: false,
        })

        createWorkstationSeat(centralOffice, {
            id: `office-lower-row-3-${side}`,
            label: `중앙 아래 3행 ${sideLabel}`,
            x,
            y: 294,
            width: deskWidth,
            height: deskHeight,
            facing: 'down',
            addCollision: false,
        })

        deskBounds.push(new Rectangle(x, 204, deskWidth, 46))
        deskBounds.push(new Rectangle(x, 296, deskWidth, deskHeight - 4))
    }

    // --------------------------------------------------------------------------
    // 2. 프로젝트실 (x: 16..160, y: 208..436) — QA 2석 + Editor 2석
    // --------------------------------------------------------------------------
    const projectWorkstations = new Container()
    const projectDeskWidth = 50
    const projectDeskHeight = 32

    for (const [column, x] of [34, 92].entries()) {
        const columnKey = column === 0 ? 'left' : 'right'
        const columnLabel = column === 0 ? '왼쪽' : '오른쪽'

        createWorkstationSeat(projectWorkstations, {
            id: `project-room-top-${columnKey}`,
            label: `프로젝트실 ${columnLabel} 위`,
            x,
            y: 292,
            width: projectDeskWidth,
            height: projectDeskHeight,
            facing: 'down',
            addCollision: false,
        })

        createWorkstationSeat(projectWorkstations, {
            id: `project-room-bottom-${columnKey}`,
            label: `프로젝트실 ${columnLabel} 아래`,
            x,
            y: 308,
            width: projectDeskWidth,
            height: projectDeskHeight,
            facing: 'up',
            addCollision: false,
        })

        deskBounds.push(new Rectangle(x, 294, projectDeskWidth, 44))
    }

    // --------------------------------------------------------------------------
    // 3. 회의실 테이블 및 의자(x: 416..560, y: 28..232)
    // --------------------------------------------------------------------------
    const meetingArea = createMeetingTableArea(deskSide, meetingChairFront, meetingChairSide)
    deskBounds.push(meetingArea.bounds)

    furniture.addChild(centralOffice, projectWorkstations, meetingArea.container)
    return { container: furniture, seats, deskBounds, pcTextures }
}
