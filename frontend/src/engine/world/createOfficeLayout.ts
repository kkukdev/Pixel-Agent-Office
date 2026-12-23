import { Assets, Container, Texture, Ticker } from 'pixi.js'

import { createFurnitureLayout } from './createFurnitureLayout'
import { createMovementDemo } from './createMovementDemo'
import { loadOfficeCharacterSheet } from './createOfficeCharacter'
import { createOfficeDecor } from './createOfficeDecor'
import { buildOfficeStructure, OFFICE_MAP_SIZE, WALL_CLEARANCE } from './createOfficeStructure'
import { createOfficeSeatController } from './officeSeatController'
import {
    OFFICE_CHARACTER_COUNT,
    OFFICE_UPPER_CENTER_SEAT_ID,
    type OfficeSeatAssignments,
    type OfficeSeatHover,
    type OfficeSeatOption,
    type OfficeSeatVisualStatus,
} from './officeSeat'


export { OFFICE_MAP_SIZE }

export type DeveloperSeatStatus = 'unknown' | 'idle' | 'queued' | 'running'

/** 장면 준비 후 좌석 배정·역할 표시·선택을 동기화하는 Pixi 제어 계약 */
export interface OfficeControls {
    seatOptions: OfficeSeatOption[]
    applySeatAssignments: (assignments: OfficeSeatAssignments | null) => OfficeSeatOption[]
    playMovementDemo: (() => void) | null
    setRoleStatuses: (statuses: ReadonlyMap<string, OfficeSeatVisualStatus>) => void
    setSelectedSeat: (seatId: string | null) => void
}


/**
 * 바닥·벽·가구·소품을 조립하고 15석 좌석 제어기와 대표실 왕복 이동 시연을 연결한 오피스 장면 생성
 *
 * @param ticker PixiJS 애니메이션 Ticker
 * @param onSeatSelect 좌석 클릭 콜백
 * @param onSeatHover 좌석 호버 상태 콜백
 * @returns 오피스 루트 컨테이너 및 제어 핸들
 */
export async function createOfficeLayout(
    ticker: Ticker,
    onSeatSelect: (seatId: string) => void,
    onSeatHover?: (hover: OfficeSeatHover | null) => void,
) {
    const base = `${import.meta.env.BASE_URL}assets/`

    const [
        floorTexture,
        wallAtlas,
        plainFloor,
        gridFloor,
        checkFloor,
        statusRunningTexture,
        statusApprovalTexture,
        statusFailedTexture,
        furnitureLayout,
        decor,
    ] = await Promise.all([
        Assets.load<Texture>(`${base}floors/floor_6.png`),
        Assets.load<Texture>(`${base}walls/wall_0.png`),
        Assets.load<Texture>(`${base}floors/floor_0.png`),
        Assets.load<Texture>(`${base}floors/floor_3.png`),
        Assets.load<Texture>(`${base}floors/floor_7.png`),
        Assets.load<Texture>(`${base}custom/status_running.png`),
        Assets.load<Texture>(`${base}custom/status_approval.png`),
        Assets.load<Texture>(`${base}custom/status_failed.png`),
        createFurnitureLayout(),
        createOfficeDecor(),
    ])

    const { container: furniture, seats, deskBounds, pcTextures } = furnitureLayout

    const characterSheets = await Promise.all(
        Array.from({ length: OFFICE_CHARACTER_COUNT }, (_, appearance) => loadOfficeCharacterSheet(appearance)),
    ).catch((error) => {
        furniture.destroy({ children: true })
        decor.carpets.destroy({ children: true })
        decor.floorProps.destroy({ children: true })
        decor.wallDecor.destroy({ children: true })
        decor.dispose()
        throw error
    })

    for (const texture of [
        floorTexture,
        wallAtlas,
        plainFloor,
        gridFloor,
        checkFloor,
        statusRunningTexture,
        statusApprovalTexture,
        statusFailedTexture,
    ]) {
        texture.source.scaleMode = 'nearest'
    }

    const structure = buildOfficeStructure({
        floorTexture,
        wallAtlas,
        plainFloor,
        gridFloor,
        checkFloor,
    })

    const blockedBounds = [
        ...structure.wallBounds,
        ...deskBounds.map((desk) => desk.clone().pad(WALL_CLEARANCE)),
        ...decor.decorBounds.map((prop) => prop.clone().pad(WALL_CLEARANCE)),
    ]

    const office = new Container()
    const movingCharacters = new Container()
    const statusBubbleLayer = new Container({ eventMode: 'none' })
    const seatHighlightLayer = new Container({ eventMode: 'none' })

    // 바닥 → 방별 바닥 → 카펫 → 벽 그림자 → 가구/소품 → 벽 → 벽면 소품 → 이동 캐릭터 → 상태 배지 → 선택/호버 프레임
    office.addChild(
        structure.floor,
        structure.roomFloors,
        decor.carpets,
        structure.wallShadows,
        furniture,
        decor.floorProps,
        structure.wallFaces,
        structure.wallEdges,
        decor.wallDecor,
        movingCharacters,
        statusBubbleLayer,
        seatHighlightLayer,
    )

    const seatController = createOfficeSeatController({
        seats,
        characterSheets,
        pcTextures,
        statusTextures: {
            running: statusRunningTexture,
            approval: statusApprovalTexture,
            failed: statusFailedTexture,
        },
        statusBubbleLayer,
        seatHighlightLayer,
        ticker,
        onSeatSelect,
        onSeatHover,
    })

    const endSeat = seatController.characters.get(OFFICE_UPPER_CENTER_SEAT_ID)
    const movementDemo = endSeat
        ? createMovementDemo({
            character: endSeat.character,
            occupantLayer: endSeat.seat.occupantLayer,
            movingCharacters,
            floorBounds: structure.floorBounds,
            blockedBounds,
            ticker,
            onMovingChange: seatController.setDemoMoving,
            restoreSeatedActivity: () => seatController.restoreSeatedActivity(endSeat.seat.id),
        })
        : null

    let seatAnimationsDisposed = false

    /** 장면 제거 또는 Pixi Ticker 파괴 전에 이동·착석 콜백을 한 번만 해제 */
    function disposeSeatAnimations() {
        if (seatAnimationsDisposed) return
        seatAnimationsDisposed = true
        movementDemo?.dispose()
        seatController.dispose()
    }

    office.once('destroyed', () => {
        structure.dispose()
        decor.dispose()
        disposeSeatAnimations()
    })

    return {
        office,
        seatOptions: seatController.applySeatAssignments(null),
        applySeatAssignments: seatController.applySeatAssignments,
        playMovementDemo: movementDemo?.play ?? null,
        setRoleStatuses: seatController.setRoleStatuses,
        setSelectedSeat: seatController.setSelectedSeat,
        disposeSeatAnimations,
    }
}
