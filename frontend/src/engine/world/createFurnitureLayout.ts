import { Assets, Container, Graphics, Rectangle, Sprite, Texture } from 'pixi.js'

import {
    CENTRAL_WORKSTATIONS,
    MEETING_TABLE_PLACEMENT,
    PROJECT_WORKSTATIONS,
    WORKSTATION_COLLISION_BOUNDS,
    type WorkstationPlacement,
} from './officeFurniturePlacements'
import type { OfficeSeat } from './officeSeat'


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
    const placement = MEETING_TABLE_PLACEMENT
    meetingArea.position.set(placement.x, placement.y)

    const { halfTableWidth, segmentHeight, segmentPitch } = placement
    const tableWidth = halfTableWidth * 2

    const headChair = new Sprite(meetingChairFront)
    headChair.position.set((tableWidth - headChair.width) / 2, placement.headChairOffsetY)
    meetingArea.addChild(headChair)

    for (let rowIndex = 0; rowIndex < placement.rowCount; rowIndex++) {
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

        for (const offsetY of placement.sideChairOffsetsY) {
            const y = rowY + offsetY

            const leftChair = new Sprite(meetingChairSide)
            leftChair.position.set(-placement.sideChairOffsetX, y)

            const rightChair = new Sprite(meetingChairSide)
            rightChair.scale.x = -1
            rightChair.position.set(tableWidth + placement.sideChairOffsetX, y)

            meetingArea.addChild(leftChair, rightChair)
        }
    }

    return {
        container: meetingArea,
        bounds: new Rectangle(...placement.collision),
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
    const deskBounds = WORKSTATION_COLLISION_BOUNDS.map((bounds) => new Rectangle(...bounds))

    /** 배치 좌표에 책상·모니터·의자와 캐릭터 레이어를 기존 깊이 순서로 생성 */
    function createWorkstationSeat(
        parent: Container,
        { id, label, x, y, width, height, facing }: WorkstationPlacement,
    ) {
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
    }

    const centralOffice = new Container()
    const projectWorkstations = new Container()
    for (const placement of CENTRAL_WORKSTATIONS) createWorkstationSeat(centralOffice, placement)
    for (const placement of PROJECT_WORKSTATIONS) createWorkstationSeat(projectWorkstations, placement)

    // --------------------------------------------------------------------------
    // 3. 회의실 테이블 및 의자(x: 416..560, y: 28..232)
    // --------------------------------------------------------------------------
    const meetingArea = createMeetingTableArea(deskSide, meetingChairFront, meetingChairSide)
    deskBounds.push(meetingArea.bounds)

    furniture.addChild(centralOffice, projectWorkstations, meetingArea.container)
    return { container: furniture, seats, deskBounds, pcTextures }
}
