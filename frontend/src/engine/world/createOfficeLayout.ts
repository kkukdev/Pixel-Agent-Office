import { Assets, Container, Graphics, Rectangle, Sprite, Texture, TilingSprite, Ticker } from 'pixi.js'

import { findOfficePath } from './officeNavigation'
import { createFurnitureLayout } from './createFurnitureLayout'
import { createOfficeDecor } from './createOfficeDecor'
import { createOfficeCharacter, loadOfficeCharacterSheet } from './createOfficeCharacter'

import {
    getRoleWorkingActivity,
    OFFICE_CHARACTER_COUNT,
    OFFICE_UPPER_CENTER_SEAT_ID,
    type OfficeCharacterActivity,
    type OfficeFacing,
    type OfficeSeatAssignment,
    type OfficeSeatAssignments,
    type OfficeSeatHover,
    type OfficeSeatOption,
    type OfficeSeatVisualStatus,
} from './officeSeat'


export type DeveloperSeatStatus = 'unknown' | 'idle' | 'queued' | 'running'

export interface OfficeControls {
    seatOptions: OfficeSeatOption[]
    applySeatAssignments: (assignments: OfficeSeatAssignments | null) => OfficeSeatOption[]
    playMovementDemo: (() => void) | null
    setRoleStatuses: (statuses: ReadonlyMap<string, OfficeSeatVisualStatus>) => void
    setSelectedSeat: (seatId: string | null) => void
}

// 컴팩트 와이드스크린 오피스 맵 크기: 36칸 x 28칸, 각 칸은 16px (타일 크기)
export const OFFICE_MAP_SIZE = {
    width: 576,
    height: 448,
}


/**
 * 바닥, 벽, 가구, 공용 소품을 배치하고 좌석에 캐릭터·상태 배지·모니터 연출을 연결해 오피스 장면을 생성
 * 중앙 위쪽 맨 위 가운데 좌석의 캐릭터에는 대표실 왕복 이동 시연 동작 연결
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

    const office = new Container()

    // 중앙 공용 바닥 타일 (544 x 408)
    const floor = new TilingSprite({
        texture: floorTexture,
        width: 544,
        height: 408,
    })
    floor.position.set(16, 28)
    floor.tint = 0xbc956f

    // 방별 바닥 구획
    const roomFloors = new Container()

    const rooms = [
        // 대표실
        { left: 16, top: 28, right: 160, bottom: 208, texture: floorTexture, tint: 0xb68564 },
        // 프로젝트실
        { left: 16, top: 208, right: 160, bottom: 436, texture: gridFloor, tint: 0x8caba8 },
        // 회의실
        { left: 416, top: 28, right: 560, bottom: 232, texture: plainFloor, tint: 0x6f97ad },
        // 탕비실
        { left: 416, top: 232, right: 560, bottom: 436, texture: gridFloor, tint: 0xc2b692 },
        // 쇼룸 / 라운지
        { left: 160, top: 362, right: 416, bottom: 436, texture: checkFloor, tint: 0x82949d },
    ]

    for (const { left, top, right, bottom, texture, tint } of rooms) {
        const roomFloor = new TilingSprite({
            texture,
            width: right - left,
            height: bottom - top,
        })
        roomFloor.position.set(left, top)
        roomFloor.tint = tint
        roomFloors.addChild(roomFloor)
    }

    // 벽 텍스처 생성
    const wallTexture = new Texture({
        source: wallAtlas.source,
        frame: new Rectangle(48, 0, 16, 32),
    })
    office.once('destroyed', () => {
        wallTexture.destroy()
        decor.dispose()
    })

    const wallShadows = new Graphics()
    const wallFaces = new Container()
    const wallEdges = new Graphics()

    // [왼쪽 X, 오른쪽 X, 바닥과 만나는 Y, 화면에 보이는 벽 높이]
    const horizontalWalls = [
        [16, 560, 28, 24],   // 위쪽 외벽 (24px 건축 벽면)
        [16, 266, 436, 7],   // 아래쪽 외벽 왼쪽
        [322, 560, 436, 7],  // 아래쪽 외벽 오른쪽
        [16, 160, 208, 14],  // 대표실과 프로젝트실 사이
        [416, 560, 232, 16], // 회의실과 탕비실 사이
        [160, 266, 362, 10], // 쇼룸 개구부 왼쪽
        [342, 416, 362, 10], // 쇼룸 개구부 오른쪽
    ] as const

    for (const [left, right, y, height] of horizontalWalls) {
        const width = right - left
        const top = y - height
        const wall = new TilingSprite({
            texture: wallTexture,
            width,
            height,
            tileScale: { x: 1, y: height / wallTexture.height },
        })
        wall.position.set(left, top)
        wall.tint = 0x5c768c
        wallFaces.addChild(wall)

        wallEdges.rect(left, top, width, 2).fill(0x9cb3c5)
        wallEdges.rect(left, y, width, 2).fill(0x273947)
        wallShadows.rect(left, y + 2, width, 4).fill({ color: 0x0e161e, alpha: 0.22 })
    }

    // 세로 벽과 출입구 개구부: [벽의 중심 X, 시작 Y, 끝 Y]
    const verticalWalls = [
        [16, 28, 436],   // 왼쪽 외벽
        [560, 28, 436],  // 오른쪽 외벽
        [160, 28, 154],  // 대표실 입구 Y = 154..194
        [160, 194, 222], // 프로젝트실 입구 Y = 222..258
        [160, 258, 436],
        [416, 28, 182],  // 회의실 입구 Y = 182..218
        [416, 218, 244], // 탕비실 입구 Y = 244..280
        [416, 280, 436],
    ] as const

    for (const [x, top, bottom] of verticalWalls) {
        const height = bottom - top

        wallEdges.rect(x - 4, top, 9, height).fill(0x273947)
        wallEdges.rect(x - 3, top, 6, height).fill(0x5c768c)
        wallEdges.rect(x - 2, top, 2, height).fill(0x9cb3c5)
    }

    const floorBounds = new Rectangle(floor.x, floor.y, floor.width, floor.height)
    const wallClearance = 6
    const wallBounds = [
        ...horizontalWalls.map(([left, right, y, height]) =>
            new Rectangle(left, y - height, right - left, height + 2),
        ),
        ...verticalWalls.map(([x, top, bottom]) =>
            new Rectangle(x - 4, top, 9, bottom - top),
        ),
    ].map((wall) => wall.pad(wallClearance))

    const blockedBounds = [
        ...wallBounds,
        ...deskBounds.map((desk) => desk.clone().pad(wallClearance)),
        ...decor.decorBounds.map((prop) => prop.clone().pad(wallClearance)),
    ]

    const movingCharacters = new Container()
    const statusBubbleLayer = new Container({ eventMode: 'none' })
    const seatHighlightLayer = new Container({ eventMode: 'none' })
    const hoverFrame = new Graphics({ eventMode: 'none' })
    const selectionFrame = new Graphics({ eventMode: 'none' })
    seatHighlightLayer.addChild(hoverFrame, selectionFrame)

    // 바닥 → 방별 바닥 → 카펫 → 벽 그림자 → 가구/소품 → 벽 → 벽면 소품 → 이동 캐릭터 → 상태 배지 → 선택/호버 프레임
    office.addChild(
        floor,
        roomFloors,
        decor.carpets,
        wallShadows,
        furniture,
        decor.floorProps,
        wallFaces,
        wallEdges,
        decor.wallDecor,
        movingCharacters,
        statusBubbleLayer,
        seatHighlightLayer,
    )

    const characters = new Map(seats.map((seat, index) => {
        const defaultAppearance = index % OFFICE_CHARACTER_COUNT
        const defaultSheet = characterSheets[defaultAppearance]
        const character = createOfficeCharacter(defaultSheet, seat.facing)
        seat.occupantLayer.addChild(character.sprite)

        character.sprite.eventMode = 'static'
        character.sprite.cursor = 'pointer'
        character.sprite.on('pointertap', () => onSeatSelect(seat.id))

        const seatPos = statusBubbleLayer.toLocal({ x: 0, y: 0 }, seat.occupantLayer)
        const statusBubble = new Sprite(statusRunningTexture)
        statusBubble.eventMode = 'none'
        statusBubble.position.set(Math.round(seatPos.x), Math.round(seatPos.y) - 14)
        statusBubble.visible = false
        statusBubbleLayer.addChild(statusBubble)

        return [
            seat.id,
            {
                seat,
                character,
                defaultAppearance,
                defaultSheet,
                statusBubble,
                statusBubbleBaseY: Math.round(seatPos.y) - 14,
                assignment: undefined as OfficeSeatAssignment | undefined,
                visualStatus: 'idle' as OfficeSeatVisualStatus,
                activity: 'idle' as OfficeCharacterActivity,
                phaseOffset: index % 3,
            },
        ]
    }))

    let selectedSeatId: string | null = null
    let hoveredSeatId: string | null = null
    let roleStatuses: ReadonlyMap<string, OfficeSeatVisualStatus> = new Map()
    let isDemoMoving = false
    let activityElapsedMs = 0
    let lastActivityTick = -1

    const prefersReducedMotion = () =>
        typeof window !== 'undefined'
        && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches

    function drawPixelHighlight(
        target: Graphics,
        seatId: string | null,
        style: { fill: number; fillAlpha: number; stroke: number; accent: number; showPointer: boolean },
    ) {
        target.clear()
        if (!seatId) return

        const entry = characters.get(seatId)
        if (!entry || !entry.character.sprite.visible) return

        const pos = seatHighlightLayer.toLocal({ x: 0, y: 0 }, entry.seat.occupantLayer)
        const x = Math.round(pos.x) - 3
        const y = Math.round(pos.y) + 2
        const w = 22
        const h = 30

        target.rect(x, y, w, h).fill({ color: style.fill, alpha: style.fillAlpha })
        target.rect(x - 1, y - 1, w + 2, 1).fill(0x121a22)
        target.rect(x - 1, y + h, w + 2, 1).fill(0x121a22)
        target.rect(x - 1, y, 1, h).fill(0x121a22)
        target.rect(x + w, y, 1, h).fill(0x121a22)

        const arm = 5
        target.rect(x, y, arm, 2).fill(style.stroke)
        target.rect(x, y, 2, arm).fill(style.stroke)

        target.rect(x + w - arm, y, arm, 2).fill(style.stroke)
        target.rect(x + w - 2, y, 2, arm).fill(style.stroke)

        target.rect(x, y + h - 2, arm, 2).fill(style.stroke)
        target.rect(x, y + h - arm, 2, arm).fill(style.stroke)

        target.rect(x + w - arm, y + h - 2, arm, 2).fill(style.stroke)
        target.rect(x + w - 2, y + h - arm, 2, arm).fill(style.stroke)

        target.rect(x, y, 1, 1).fill(style.accent)
        target.rect(x + w - 1, y, 1, 1).fill(style.accent)
        target.rect(x, y + h - 1, 1, 1).fill(style.accent)
        target.rect(x + w - 1, y + h - 1, 1, 1).fill(style.accent)

        if (style.showPointer) {
            const cx = x + Math.floor(w / 2)
            const py = y - 6
            target.rect(cx - 3, py - 1, 6, 3).fill(0x121a22)
            target.rect(cx - 2, py, 4, 1).fill(style.accent)
            target.rect(cx - 1, py + 1, 2, 1).fill(style.stroke)
            target.rect(cx - 1, py + 2, 2, 1).fill(0x121a22)
        }
    }

    function redrawSeatHighlights() {
        drawPixelHighlight(selectionFrame, selectedSeatId, {
            fill: 0x8fb5d0,
            fillAlpha: 0.2,
            stroke: 0x8fb5d0,
            accent: 0xeaf1f5,
            showPointer: true,
        })

        const hoverTarget = hoveredSeatId && hoveredSeatId !== selectedSeatId ? hoveredSeatId : null
        drawPixelHighlight(hoverFrame, hoverTarget, {
            fill: 0x6c9fa5,
            fillAlpha: 0.14,
            stroke: 0x6c9fa5,
            accent: 0xd1e1eb,
            showPointer: false,
        })
    }

    function emitSeatHover(seatId: string | null) {
        if (!onSeatHover) return
        if (!seatId) {
            onSeatHover(null)
            return
        }

        const entry = characters.get(seatId)
        if (!entry || !entry.character.sprite.visible) {
            onSeatHover(null)
            return
        }

        const globalTopCenter = entry.seat.occupantLayer.toGlobal({ x: 8, y: 2 })

        onSeatHover({
            seatId,
            seatLabel: entry.seat.label,
            roleId: entry.assignment?.roleId ?? null,
            roleLabel: entry.assignment?.roleLabel ?? null,
            status: entry.visualStatus,
            xRatio: globalTopCenter.x / OFFICE_MAP_SIZE.width,
            yRatio: globalTopCenter.y / OFFICE_MAP_SIZE.height,
        })
    }

    for (const [seatId, entry] of characters) {
        entry.character.sprite.on('pointerover', () => {
            hoveredSeatId = seatId
            redrawSeatHighlights()
            emitSeatHover(seatId)
        })
        entry.character.sprite.on('pointerout', () => {
            if (hoveredSeatId === seatId) {
                hoveredSeatId = null
                redrawSeatHighlights()
                emitSeatHover(null)
            }
        })
    }

    function setSelectedSeat(seatId: string | null) {
        selectedSeatId = seatId
        redrawSeatHighlights()
    }

    function hasActiveSeatedAnimation() {
        for (const entry of characters.values()) {
            if (!entry.character.sprite.visible) continue
            if (entry.visualStatus === 'running' || entry.visualStatus === 'waiting_approval') {
                return true
            }
        }
        return false
    }

    function syncTickerState() {
        const needsAnimation = isDemoMoving || (hasActiveSeatedAnimation() && !prefersReducedMotion())
        if (needsAnimation) {
            if (!ticker.started) ticker.start()
        } else if (ticker.started) {
            ticker.stop()
        }
    }

    function applyVisualFrames(tickIndex: number) {
        const reduced = prefersReducedMotion()

        for (const [id, entry] of characters) {
            const visible = entry.character.sprite.visible
            const isRunning = visible && entry.visualStatus === 'running'

            // 1. PC 모니터 ON/OFF 및 실행 중 화면 프레임 애니메이션
            if (entry.seat.facing === 'up') {
                entry.seat.pcSprite.texture = isRunning
                    ? pcTextures.frontOn[(tickIndex + entry.phaseOffset) % pcTextures.frontOn.length]
                    : pcTextures.frontOff
            } else if (entry.seat.screenGlow) {
                entry.seat.screenGlow.visible = isRunning
                if (isRunning) {
                    entry.seat.screenGlow.alpha = reduced || (tickIndex + entry.phaseOffset) % 2 === 0 ? 1 : 0.65
                }
            }

            // 2. 머리 위 상태 말풍선 (실제 서버 상태와만 연동, 대기 중엔 숨김)
            if (!visible || entry.visualStatus === 'idle') {
                entry.statusBubble.visible = false
            } else if (entry.visualStatus === 'running') {
                entry.statusBubble.texture = statusRunningTexture
                entry.statusBubble.y = entry.statusBubbleBaseY
                entry.statusBubble.visible = true
            } else if (entry.visualStatus === 'waiting_approval' || entry.visualStatus === 'queued') {
                entry.statusBubble.texture = statusApprovalTexture
                const bobOffset = !reduced && entry.visualStatus === 'waiting_approval' && tickIndex % 2 === 1 ? -1 : 0
                entry.statusBubble.y = entry.statusBubbleBaseY + bobOffset
                entry.statusBubble.visible = true
            } else {
                entry.statusBubble.texture = statusFailedTexture
                entry.statusBubble.y = entry.statusBubbleBaseY
                entry.statusBubble.visible = true
            }

            // 3. 착석 캐릭터 포즈 (이동 시연 중인 끝자리는 걷기 포즈 유지)
            if (!visible) continue
            if (isDemoMoving && id === OFFICE_UPPER_CENTER_SEAT_ID) continue

            if (entry.activity === 'idle') {
                entry.character.setActivity('idle', 0)
            } else {
                entry.character.setActivity(entry.activity, tickIndex + entry.phaseOffset)
            }
        }
    }

    function recomputeSeatVisualStates() {
        // 실제 실행 임대(leased_seats)가 잡힌 좌석이 있는 역할은 보조 'running' 상태를 중복 표시하지 않는다.
        const rolesWithLeasedRunner = new Set<string>()
        for (const entry of characters.values()) {
            if (entry.character.sprite.visible && entry.assignment?.isRunning) {
                rolesWithLeasedRunner.add(entry.assignment.roleId)
            }
        }

        // 역할별 보조 상태(승인 대기·대기열·실패·fallback 실행)는 해당 역할의 첫 유휴 좌석에 표시
        const appliedFallbackRoles = new Set<string>()

        for (const entry of characters.values()) {
            if (!entry.character.sprite.visible) {
                entry.visualStatus = 'idle'
                entry.activity = 'idle'
                continue
            }

            if (entry.assignment?.isRunning) {
                entry.visualStatus = 'running'
                entry.activity = getRoleWorkingActivity(entry.assignment.roleId)
                continue
            }

            const roleId = entry.assignment?.roleId
            const roleStatus = roleId ? roleStatuses.get(roleId) : undefined
            const skipDuplicateRunning = roleStatus === 'running' && roleId !== undefined && rolesWithLeasedRunner.has(roleId)

            if (roleId && roleStatus && roleStatus !== 'idle' && !skipDuplicateRunning && !appliedFallbackRoles.has(roleId)) {
                appliedFallbackRoles.add(roleId)
                entry.visualStatus = roleStatus
                entry.activity = roleStatus === 'running' ? getRoleWorkingActivity(roleId) : 'idle'
            } else {
                entry.visualStatus = 'idle'
                entry.activity = 'idle'
            }
        }

        applyVisualFrames(Math.max(0, lastActivityTick))
        syncTickerState()
        if (hoveredSeatId) emitSeatHover(hoveredSeatId)
    }

    const updateSeatedActivities = (frame: Ticker) => {
        if (!hasActiveSeatedAnimation() || prefersReducedMotion()) return

        activityElapsedMs += frame.deltaMS
        const tickIndex = Math.floor(activityElapsedMs / 360)
        if (tickIndex === lastActivityTick) return

        lastActivityTick = tickIndex
        applyVisualFrames(tickIndex)
    }

    ticker.add(updateSeatedActivities)

    office.once('destroyed', () => {
        ticker.remove(updateSeatedActivities)
        if (ticker.started) ticker.stop()
    })

    function setRoleStatuses(nextStatuses: ReadonlyMap<string, OfficeSeatVisualStatus>) {
        roleStatuses = new Map(nextStatuses)
        recomputeSeatVisualStates()
    }

    function applySeatAssignments(assignments: OfficeSeatAssignments | null): OfficeSeatOption[] {
        for (const [seatId, assignment] of assignments ?? []) {
            if (!characters.has(seatId) || !characterSheets[assignment.appearance]) {
                throw new Error('오피스에 적용할 수 없는 좌석 설정입니다.')
            }
        }

        const seatOptions: OfficeSeatOption[] = []
        for (const [id, entry] of characters) {
            const { seat, character, defaultSheet, defaultAppearance } = entry
            const assignment = assignments?.get(id)
            const isOccupied = assignments === null || assignment !== undefined

            entry.assignment = assignment
            character.sprite.visible = isOccupied
            character.sprite.eventMode = isOccupied ? 'static' : 'none'
            if (!isOccupied) {
                entry.visualStatus = 'idle'
                entry.activity = 'idle'
                continue
            }

            const appearance = assignment ? assignment.appearance : defaultAppearance
            character.setSheet(assignment ? characterSheets[assignment.appearance] : defaultSheet)

            const roleLabel = assignment?.roleId === 'pm'
                ? `${assignment.roleLabel} (자동 계획)`
                : assignment?.roleLabel
            const positionLabel = roleLabel ? `${roleLabel} · ${seat.label}` : seat.label
            const label = assignment?.isRunning ? `${positionLabel} · 실행 중` : positionLabel
            seatOptions.push({
                id,
                label,
                seatLabel: seat.label,
                roleId: assignment?.roleId ?? null,
                roleLabel: assignment?.roleLabel ?? null,
                appearance,
                isRunning: Boolean(assignment?.isRunning),
            })
        }

        recomputeSeatVisualStates()
        redrawSeatHighlights()

        return seatOptions
    }

    const endSeat = characters.get(OFFICE_UPPER_CENTER_SEAT_ID)
    let playMovementDemo: OfficeControls['playMovementDemo'] = null

    if (endSeat) {
        const { sprite: character, setPose, setActivity } = endSeat.character
        const { occupantLayer } = endSeat.seat

        playMovementDemo = () => {
            if (isDemoMoving || !character.visible) return

            const returningToSeat = character.parent === movingCharacters
            const seatPosition = movingCharacters.toLocal({ x: 0, y: 0 }, occupantLayer)

            // 16×32 스프라이트 좌상단 기준 (발 위치 = x + 8, y + 30)
            const aisleTop = { x: 186, y: 38 }
            const ownerDoorway = { x: 152, y: 144 }
            const ownerRoomTarget = { x: 118, y: 38 }
            const seatTarget = { x: seatPosition.x, y: seatPosition.y }

            const requestedWaypoints = returningToSeat
                ? [ownerDoorway, aisleTop, seatTarget]
                : [aisleTop, ownerDoorway, ownerRoomTarget]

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

            isDemoMoving = true

            if (!returningToSeat) {
                movingCharacters.reparentChild(character)
            }

            const walkColumns = [0, 1, 2, 1] as const
            const speed = 76
            let waypointIndex = 0
            let walkElapsedMs = 0

            const updateMovement = (frame: Ticker) => {
                const target = waypoints[waypointIndex]
                const dx = target.x - character.x
                const dy = target.y - character.y
                const distance = Math.hypot(dx, dy)
                const step = speed * frame.deltaMS / 1000

                walkElapsedMs += frame.deltaMS

                const walkIndex = Math.floor(walkElapsedMs / 120) % walkColumns.length
                setPose(target.facing, walkColumns[walkIndex])

                if (distance <= step) {
                    character.position.set(target.x, target.y)
                    waypointIndex++

                    if (waypointIndex === waypoints.length) {
                        if (returningToSeat) {
                            occupantLayer.addChild(character)
                            character.position.set(0, 0)
                            setActivity(endSeat.activity, Math.max(0, lastActivityTick) + endSeat.phaseOffset)
                        } else {
                            setPose(target.facing)
                        }

                        ticker.remove(updateMovement)
                        isDemoMoving = false
                        syncTickerState()
                    }
                    return
                }

                character.x += dx / distance * step
                character.y += dy / distance * step
            }

            ticker.add(updateMovement)
            syncTickerState()
        }
    }

    return {
        office,
        seatOptions: applySeatAssignments(null),
        applySeatAssignments,
        playMovementDemo,
        setRoleStatuses,
        setSelectedSeat,
    }
}
