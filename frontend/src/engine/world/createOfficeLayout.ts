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
} from './officeSeat'


export type DeveloperSeatStatus = 'unknown' | 'idle' | 'queued' | 'running'

export interface OfficeControls {
  seatOptions: OfficeSeatOption[]
  applySeatAssignments: (assignments: OfficeSeatAssignments | null) => OfficeSeatOption[]
  playMovementDemo: (() => void) | null
  setDeveloperStatus: (status: DeveloperSeatStatus) => void
  setSelectedSeat: (seatId: string | null) => void
}

// 컴팩트 와이드스크린 오피스 맵 크기: 36칸 x 28칸, 각 칸은 16px (타일 크기)
export const OFFICE_MAP_SIZE = {
  width: 576,
  height: 448,
}


/**
 * 바닥, 벽, 가구, 공용 소품을 배치하고 좌석에 캐릭터를 연결해 오피스 장면을 생성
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
    createFurnitureLayout(),
    createOfficeDecor(),
  ])

  const { container: furniture, seats, deskBounds } = furnitureLayout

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

  const characters = new Map(seats.map((seat, index) => {
    const defaultAppearance = index % OFFICE_CHARACTER_COUNT
    const defaultSheet = characterSheets[defaultAppearance]
    const character = createOfficeCharacter(defaultSheet, seat.facing)
    seat.occupantLayer.addChild(character.sprite)

    character.sprite.eventMode = 'static'
    character.sprite.cursor = 'pointer'
    character.sprite.on('pointertap', () => onSeatSelect(seat.id))

    return [
      seat.id,
      {
        seat,
        character,
        defaultAppearance,
        defaultSheet,
        assignment: undefined as OfficeSeatAssignment | undefined,
        activity: 'idle' as OfficeCharacterActivity,
        phaseOffset: index % 2,
      },
    ]
  }))

  for (const texture of [
    floorTexture,
    wallAtlas,
    plainFloor,
    gridFloor,
    checkFloor,
    statusRunningTexture,
    statusApprovalTexture,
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
    // 바닥에 떨어지는 은은한 픽셀 벽 그림자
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
  const seatHighlightLayer = new Container({ eventMode: 'none' })
  const hoverFrame = new Graphics({ eventMode: 'none' })
  const selectionFrame = new Graphics({ eventMode: 'none' })
  seatHighlightLayer.addChild(hoverFrame, selectionFrame)

  // 바닥 → 방별 바닥 → 카펫 → 벽 그림자 → 가구/소품 → 벽 → 벽면 소품 → 이동 캐릭터 → 선택/호버 프레임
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
    seatHighlightLayer,
  )

  let selectedSeatId: string | null = null
  let hoveredSeatId: string | null = null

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

    // 은은한 선택 배경과 어두운 1px 대비 외곽선
    target.rect(x, y, w, h).fill({ color: style.fill, alpha: style.fillAlpha })
    target.rect(x - 1, y - 1, w + 2, 1).fill(0x121a22)
    target.rect(x - 1, y + h, w + 2, 1).fill(0x121a22)
    target.rect(x - 1, y, 1, h).fill(0x121a22)
    target.rect(x + w, y, 1, h).fill(0x121a22)

    // 4개 모서리 픽셀 브래킷
    const arm = 5
    target.rect(x, y, arm, 2).fill(style.stroke)
    target.rect(x, y, 2, arm).fill(style.stroke)

    target.rect(x + w - arm, y, arm, 2).fill(style.stroke)
    target.rect(x + w - 2, y, 2, arm).fill(style.stroke)

    target.rect(x, y + h - 2, arm, 2).fill(style.stroke)
    target.rect(x, y + h - arm, 2, arm).fill(style.stroke)

    target.rect(x + w - arm, y + h - 2, arm, 2).fill(style.stroke)
    target.rect(x + w - 2, y + h - arm, 2, arm).fill(style.stroke)

    // 모서리 픽셀 하이라이트 점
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
    const isRunning = entry.activity !== 'idle' || Boolean(entry.assignment?.isRunning)

    onSeatHover({
      seatId,
      seatLabel: entry.seat.label,
      roleId: entry.assignment?.roleId ?? null,
      roleLabel: entry.assignment?.roleLabel ?? null,
      isRunning,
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

  const defaultDeveloperSeatId = 'office-lower-row-1-left'
  let activeDeveloperSeatId: string | undefined = defaultDeveloperSeatId
  let currentDeveloperStatus: DeveloperSeatStatus = 'unknown'
  let isDemoMoving = false
  let activityElapsedMs = 0
  let lastActivityTick = -1

  const prefersReducedMotion = () =>
    typeof window !== 'undefined'
    && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches

  function hasActiveSeatedAnimation() {
    for (const entry of characters.values()) {
      if (entry.character.sprite.visible && entry.activity !== 'idle') {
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

  function applyActivityFrames(tickIndex: number) {
    for (const [id, entry] of characters) {
      if (!entry.character.sprite.visible) continue
      if (isDemoMoving && id === OFFICE_UPPER_CENTER_SEAT_ID) continue

      if (entry.activity === 'idle') {
        entry.character.setActivity('idle', 0)
      } else {
        entry.character.setActivity(entry.activity, tickIndex + entry.phaseOffset)
      }
    }
  }

  const updateSeatedActivities = (frame: Ticker) => {
    if (!hasActiveSeatedAnimation() || prefersReducedMotion()) return

    activityElapsedMs += frame.deltaMS
    const tickIndex = Math.floor(activityElapsedMs / 360)
    if (tickIndex === lastActivityTick) return

    lastActivityTick = tickIndex
    applyActivityFrames(tickIndex)
  }

  ticker.add(updateSeatedActivities)

  const badge = new Container({ eventMode: 'none' })
  const statusBubble = new Sprite(statusRunningTexture)
  statusBubble.eventMode = 'none'
  statusBubble.position.set(0, -14)
  statusBubble.visible = false
  badge.addChild(statusBubble)

  function syncDeveloperFallbackActivity() {
    if (!activeDeveloperSeatId) return
    const entry = characters.get(activeDeveloperSeatId)
    if (!entry) return

    if (currentDeveloperStatus === 'running') {
      entry.activity = 'typing'
    } else if (entry.activity === 'typing' && currentDeveloperStatus !== 'unknown') {
      entry.activity = 'idle'
    }

    applyActivityFrames(Math.max(0, lastActivityTick))
    syncTickerState()
  }

  function setDeveloperStatus(status: DeveloperSeatStatus) {
    currentDeveloperStatus = status
    statusBubble.visible = false

    if (status === 'running') {
      statusBubble.texture = statusRunningTexture
      statusBubble.visible = true
    } else if (status === 'queued') {
      statusBubble.texture = statusApprovalTexture
      statusBubble.visible = true
    }

    syncDeveloperFallbackActivity()
  }

  office.once('destroyed', () => {
    ticker.remove(updateSeatedActivities)
    if (ticker.started) ticker.stop()
    if (!badge.destroyed) badge.destroy({ children: true })
  })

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
        entry.activity = 'idle'
        continue
      }

      const appearance = assignment ? assignment.appearance : defaultAppearance
      character.setSheet(assignment ? characterSheets[assignment.appearance] : defaultSheet)
      entry.activity = assignment?.isRunning
        ? getRoleWorkingActivity(assignment.roleId)
        : 'idle'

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

    activeDeveloperSeatId = assignments === null
      ? defaultDeveloperSeatId
      : [...assignments].find(([, assignment]) => assignment.roleId === 'developer')?.[0]
    const badgeLayer = activeDeveloperSeatId && characters.get(activeDeveloperSeatId)?.seat.occupantLayer

    if (badgeLayer) badgeLayer.addChild(badge)
    else badge.removeFromParent()

    // 실행 중 임대가 아직 좌석에 잡히기 전에도 Developer 작업 상태를 반영
    if (activeDeveloperSeatId && currentDeveloperStatus === 'running') {
      const devEntry = characters.get(activeDeveloperSeatId)
      if (devEntry && devEntry.activity === 'idle') {
        devEntry.activity = 'typing'
      }
    }

    applyActivityFrames(Math.max(0, lastActivityTick))
    syncTickerState()
    redrawSeatHighlights()
    if (hoveredSeatId) emitSeatHover(hoveredSeatId)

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
    setDeveloperStatus,
    setSelectedSeat,
  }
}
