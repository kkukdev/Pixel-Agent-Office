import { Container, Graphics, Sprite, Texture, Ticker } from 'pixi.js'

import { createOfficeCharacter } from './createOfficeCharacter'
import type { OfficePcTextures } from './createFurnitureLayout'
import { OFFICE_MAP_SIZE } from './createOfficeStructure'
import {
    getRoleWorkingActivity,
    OFFICE_CHARACTER_COUNT,
    OFFICE_UPPER_CENTER_SEAT_ID,
    type OfficeCharacterActivity,
    type OfficeSeat,
    type OfficeSeatAssignment,
    type OfficeSeatAssignments,
    type OfficeSeatHover,
    type OfficeSeatOption,
    type OfficeSeatVisualStatus,
} from './officeSeat'


export interface SeatStatusTextures {
    running: Texture
    approval: Texture
    failed: Texture
}

export interface OfficeSeatEntry {
    seat: OfficeSeat
    character: ReturnType<typeof createOfficeCharacter>
    defaultAppearance: number
    defaultSheet: Texture
    statusBubble: Sprite
    statusBubbleBaseY: number
    assignment: OfficeSeatAssignment | undefined
    visualStatus: OfficeSeatVisualStatus
    activity: OfficeCharacterActivity
    phaseOffset: number
}

interface HighlightStyle {
    fill: number
    fillAlpha: number
    stroke: number
    accent: number
    showPointer: boolean
}

const SELECTION_HIGHLIGHT_STYLE: HighlightStyle = {
    fill: 0x8fb5d0,
    fillAlpha: 0.2,
    stroke: 0x8fb5d0,
    accent: 0xeaf1f5,
    showPointer: true,
}

const HOVER_HIGHLIGHT_STYLE: HighlightStyle = {
    fill: 0x6c9fa5,
    fillAlpha: 0.14,
    stroke: 0x6c9fa5,
    accent: 0xd1e1eb,
    showPointer: false,
}


function prefersReducedMotion(): boolean {
    return typeof window !== 'undefined'
        && Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)').matches)
}


/**
 * 15개 좌석의 캐릭터·모니터·상태 말풍선·호버/선택 하이라이트 및 착석 애니메이션 제어기 생성
 *
 * @param options 좌석 목록, 캐릭터 시트, PC/상태 텍스처, 레이어, Ticker 및 상호작용 콜백
 * @returns 좌석 맵·배정/상태/선택 갱신 메서드 및 이동 시연 동기화 인터페이스
 */
export function createOfficeSeatController({
    seats,
    characterSheets,
    pcTextures,
    statusTextures,
    statusBubbleLayer,
    seatHighlightLayer,
    ticker,
    onSeatSelect,
    onSeatHover,
}: {
    seats: readonly OfficeSeat[]
    characterSheets: readonly Texture[]
    pcTextures: OfficePcTextures
    statusTextures: SeatStatusTextures
    statusBubbleLayer: Container
    seatHighlightLayer: Container
    ticker: Ticker
    onSeatSelect: (seatId: string) => void
    onSeatHover?: (hover: OfficeSeatHover | null) => void
}) {
    const hoverFrame = new Graphics({ eventMode: 'none' })
    const selectionFrame = new Graphics({ eventMode: 'none' })
    seatHighlightLayer.addChild(hoverFrame, selectionFrame)

    const characters = new Map<string, OfficeSeatEntry>(seats.map((seat, index) => {
        const defaultAppearance = index % OFFICE_CHARACTER_COUNT
        const defaultSheet = characterSheets[defaultAppearance]
        const character = createOfficeCharacter(defaultSheet, seat.facing)
        seat.occupantLayer.addChild(character.sprite)

        character.sprite.eventMode = 'static'
        character.sprite.cursor = 'pointer'
        character.sprite.on('pointertap', () => onSeatSelect(seat.id))

        const seatPos = statusBubbleLayer.toLocal({ x: 0, y: 0 }, seat.occupantLayer)
        const statusBubbleBaseY = Math.round(seatPos.y) - 14
        const statusBubble = new Sprite(statusTextures.running)
        statusBubble.eventMode = 'none'
        statusBubble.position.set(Math.round(seatPos.x), statusBubbleBaseY)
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
                statusBubbleBaseY,
                assignment: undefined,
                visualStatus: 'idle',
                activity: 'idle',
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

    function drawPixelHighlight(target: Graphics, seatId: string | null, style: HighlightStyle) {
        target.clear()
        if (!seatId) return

        const entry = characters.get(seatId)
        if (!entry || !entry.character.sprite.visible) return

        // 16×32 캐릭터 스프라이트 외곽을 감싸는 22×30px 픽셀 코너 브래킷 프레임 좌표 계산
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
        drawPixelHighlight(selectionFrame, selectedSeatId, SELECTION_HIGHLIGHT_STYLE)

        const hoverTarget = hoveredSeatId && hoveredSeatId !== selectedSeatId ? hoveredSeatId : null
        drawPixelHighlight(hoverFrame, hoverTarget, HOVER_HIGHLIGHT_STYLE)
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

    function hasActiveSeatedAnimation(): boolean {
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

            // 2. 머리 위 상태 말풍선(실제 서버 상태와만 연동, 대기 중엔 숨김)
            if (!visible || entry.visualStatus === 'idle') {
                entry.statusBubble.visible = false
            } else if (entry.visualStatus === 'running') {
                entry.statusBubble.texture = statusTextures.running
                entry.statusBubble.y = entry.statusBubbleBaseY
                entry.statusBubble.visible = true
            } else if (entry.visualStatus === 'waiting_approval' || entry.visualStatus === 'queued') {
                entry.statusBubble.texture = statusTextures.approval
                const bobOffset = !reduced && entry.visualStatus === 'waiting_approval' && tickIndex % 2 === 1 ? -1 : 0
                entry.statusBubble.y = entry.statusBubbleBaseY + bobOffset
                entry.statusBubble.visible = true
            } else {
                entry.statusBubble.texture = statusTextures.failed
                entry.statusBubble.y = entry.statusBubbleBaseY
                entry.statusBubble.visible = true
            }

            // 3. 착석 캐릭터 포즈(이동 시연 중인 끝자리는 걷기 포즈 유지)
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
        // 실제 실행 임대(leased_seats)가 잡힌 좌석이 있는 역할은 보조 running 상태 중복 표시 방지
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

    function setDemoMoving(moving: boolean) {
        isDemoMoving = moving
        syncTickerState()
    }

    function dispose() {
        ticker.remove(updateSeatedActivities)
        if (ticker.started) ticker.stop()
    }

    return {
        characters,
        applySeatAssignments,
        setRoleStatuses,
        setSelectedSeat,
        isDemoMoving: () => isDemoMoving,
        setDemoMoving,
        getLastActivityTick: () => lastActivityTick,
        dispose,
    }
}
