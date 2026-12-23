import { Graphics, type Container, type Texture, type Ticker } from 'pixi.js'

import type { OfficePcTextures } from './createFurnitureLayout'
import { OFFICE_MAP_SIZE } from './createOfficeStructure'
import {
    OFFICE_UPPER_CENTER_SEAT_ID,
    type OfficeSeat,
    type OfficeSeatAssignments,
    type OfficeSeatHover,
    type OfficeSeatOption,
    type OfficeSeatVisualStatus,
} from './officeSeat'
import { resolveOfficeSeatStates, type OfficeSeatState } from './officeSeatState'
import {
    createOfficeSeatVisual,
    drawSeatHighlight,
    HOVER_HIGHLIGHT_STYLE,
    renderOfficeSeatFrame,
    SELECTION_HIGHLIGHT_STYLE,
    type SeatStatusTextures,
} from './officeSeatVisuals'


/** 반복되는 착석 애니메이션을 줄여야 하는지 브라우저 설정 확인 */
function prefersReducedMotion(): boolean {
    return typeof window !== 'undefined'
        && Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)').matches)
}


/**
 * 좌석 배정·역할 상태·선택을 좌석 시각 요소와 애니메이션에 연결하는 제어기 생성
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

    const characters = new Map(seats.map((seat, index) => {
        const visual = createOfficeSeatVisual(seat, index, characterSheets, statusTextures.running, statusBubbleLayer)
        visual.character.sprite.on('pointertap', () => onSeatSelect(seat.id))
        return [seat.id, visual]
    }))

    let seatAssignments: OfficeSeatAssignments | null = null
    let seatStates = new Map<string, OfficeSeatState>()
    let selectedSeatId: string | null = null
    let hoveredSeatId: string | null = null
    let roleStatuses: ReadonlyMap<string, OfficeSeatVisualStatus> = new Map()
    let isDemoMoving = false
    let activityElapsedMs = 0
    let lastActivityTick = -1

    /** 선택과 호버가 동일 좌석이면 선택 프레임만 표시 */
    function redrawSeatHighlights() {
        const selected = selectedSeatId ? characters.get(selectedSeatId) : undefined
        const hovered = hoveredSeatId && hoveredSeatId !== selectedSeatId ? characters.get(hoveredSeatId) : undefined
        drawSeatHighlight(selectionFrame, seatHighlightLayer, selected, SELECTION_HIGHLIGHT_STYLE)
        drawSeatHighlight(hoverFrame, seatHighlightLayer, hovered, HOVER_HIGHLIGHT_STYLE)
    }

    /** 오버레이 툴팁용 좌석 상태와 장면 기준 위치 전달 */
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

        const assignment = seatAssignments?.get(seatId)

        onSeatHover({
            seatId,
            seatLabel: entry.seat.label,
            roleId: assignment?.roleId ?? null,
            roleLabel: assignment?.roleLabel ?? null,
            status: seatStates.get(seatId)?.visualStatus ?? 'idle',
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

    /** 현재 선택 좌석 변경 및 오버레이 갱신 */
    function setSelectedSeat(seatId: string | null) {
        selectedSeatId = seatId
        redrawSeatHighlights()
    }

    /** 실행·승인 대기 좌석의 반복 애니메이션 필요 여부 반환 */
    function hasActiveSeatedAnimation(): boolean {
        for (const { visualStatus } of seatStates.values()) {
            if (visualStatus === 'running' || visualStatus === 'waiting_approval') return true
        }
        return false
    }

    /** 착석 상태나 수동 이동 시연을 그릴 프레임이 있을 때만 Ticker 실행 */
    function syncTickerState() {
        const needsAnimation = isDemoMoving || (hasActiveSeatedAnimation() && !prefersReducedMotion())
        if (needsAnimation) {
            if (!ticker.started) ticker.start()
        } else if (ticker.started) {
            ticker.stop()
        }
    }

    /** 현재 상태를 좌석 모니터·말풍선·캐릭터의 표시 프레임으로 전달 */
    function applyVisualFrames(tickIndex: number) {
        const reduced = prefersReducedMotion()
        for (const [id, entry] of characters) {
            const state = seatStates.get(id)
            if (!state) continue
            renderOfficeSeatFrame(
                entry, state, tickIndex, reduced,
                isDemoMoving && id === OFFICE_UPPER_CENTER_SEAT_ID,
                pcTextures, statusTextures,
            )
        }
    }

    /** 배정 또는 역할이 바뀐 좌석의 상태 계산과 장면 갱신 */
    function recomputeSeatVisualStates() {
        seatStates = resolveOfficeSeatStates(characters.keys(), seatAssignments, roleStatuses)
        applyVisualFrames(Math.max(0, lastActivityTick))
        syncTickerState()
        if (hoveredSeatId) emitSeatHover(hoveredSeatId)
    }

    /** 감소 모션을 제외하고 360ms 단위로 착석 표시 프레임 전환 */
    const updateSeatedActivities = (frame: Ticker) => {
        if (!hasActiveSeatedAnimation() || prefersReducedMotion()) return

        activityElapsedMs += frame.deltaMS
        const tickIndex = Math.floor(activityElapsedMs / 360)
        if (tickIndex === lastActivityTick) return

        lastActivityTick = tickIndex
        applyVisualFrames(tickIndex)
    }

    ticker.add(updateSeatedActivities)

    /** 역할별 보조 상태 반영 */
    function setRoleStatuses(nextStatuses: ReadonlyMap<string, OfficeSeatVisualStatus>) {
        roleStatuses = new Map(nextStatuses)
        recomputeSeatVisualStates()
    }

    /** 좌석 배정의 ID·외형을 검증하고 캐릭터와 좌석 옵션 갱신 */
    function applySeatAssignments(assignments: OfficeSeatAssignments | null): OfficeSeatOption[] {
        for (const [seatId, assignment] of assignments ?? []) {
            if (!characters.has(seatId) || !characterSheets[assignment.appearance]) {
                throw new Error('오피스에 적용할 수 없는 좌석 설정입니다.')
            }
        }

        seatAssignments = assignments === null ? null : new Map(assignments)
        const seatOptions: OfficeSeatOption[] = []
        for (const [id, entry] of characters) {
            const { seat, character, defaultSheet, defaultAppearance } = entry
            const assignment = assignments?.get(id)
            const isOccupied = assignments === null || assignment !== undefined

            character.sprite.visible = isOccupied
            character.sprite.eventMode = isOccupied ? 'static' : 'none'
            if (!isOccupied) continue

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

    /** 이동 중에는 Ticker를 유지하고 대상 좌석의 착석 포즈 갱신 보류 */
    function setDemoMoving(moving: boolean) {
        isDemoMoving = moving
        syncTickerState()
    }

    /** 시연 캐릭터가 복귀한 좌석의 최신 착석 동작 복원 */
    function restoreSeatedActivity(seatId: string) {
        const entry = characters.get(seatId)
        const state = seatStates.get(seatId)
        if (!entry || !state) return
        entry.character.setActivity(state.activity, Math.max(0, lastActivityTick) + entry.phaseOffset)
    }

    /** 착석 애니메이션 콜백 해제 및 Ticker 정지 */
    function dispose() {
        ticker.remove(updateSeatedActivities)
        if (ticker.started) ticker.stop()
    }

    return {
        characters,
        applySeatAssignments,
        setRoleStatuses,
        setSelectedSeat,
        setDemoMoving,
        restoreSeatedActivity,
        dispose,
    }
}
