import { Sprite, type Container, type Graphics, type Texture } from 'pixi.js'

import { createOfficeCharacter } from './createOfficeCharacter'
import type { OfficePcTextures } from './createFurnitureLayout'
import { OFFICE_CHARACTER_COUNT, type OfficeSeat } from './officeSeat'
import type { OfficeSeatState } from './officeSeatState'


export interface SeatStatusTextures {
    running: Texture
    approval: Texture
    failed: Texture
}

export interface OfficeSeatVisual {
    seat: OfficeSeat
    character: ReturnType<typeof createOfficeCharacter>
    defaultAppearance: number
    defaultSheet: Texture
    statusBubble: Sprite
    statusBubbleBaseY: number
    phaseOffset: number
}

interface HighlightStyle {
    fill: number
    fillAlpha: number
    stroke: number
    accent: number
    showPointer: boolean
}

export const SELECTION_HIGHLIGHT_STYLE: HighlightStyle = {
    fill: 0x8fb5d0,
    fillAlpha: 0.2,
    stroke: 0x8fb5d0,
    accent: 0xeaf1f5,
    showPointer: true,
}

export const HOVER_HIGHLIGHT_STYLE: HighlightStyle = {
    fill: 0x6c9fa5,
    fillAlpha: 0.14,
    stroke: 0x6c9fa5,
    accent: 0xd1e1eb,
    showPointer: false,
}


/** 좌석의 캐릭터 스프라이트와 상태 말풍선 생성 및 기존 레이어 배치 */
export function createOfficeSeatVisual(
    seat: OfficeSeat,
    index: number,
    characterSheets: readonly Texture[],
    runningTexture: Texture,
    statusBubbleLayer: Container,
): OfficeSeatVisual {
    const defaultAppearance = index % OFFICE_CHARACTER_COUNT
    const defaultSheet = characterSheets[defaultAppearance]
    const character = createOfficeCharacter(defaultSheet, seat.facing)
    seat.occupantLayer.addChild(character.sprite)

    character.sprite.eventMode = 'static'
    character.sprite.cursor = 'pointer'

    const seatPos = statusBubbleLayer.toLocal({ x: 0, y: 0 }, seat.occupantLayer)
    const statusBubbleBaseY = Math.round(seatPos.y) - 14
    const statusBubble = new Sprite(runningTexture)
    statusBubble.eventMode = 'none'
    statusBubble.position.set(Math.round(seatPos.x), statusBubbleBaseY)
    statusBubble.visible = false
    statusBubbleLayer.addChild(statusBubble)

    return { seat, character, defaultAppearance, defaultSheet, statusBubble, statusBubbleBaseY, phaseOffset: index % 3 }
}


/** 좌석 상태에서 모니터·말풍선·착석 캐릭터의 현재 프레임 반영 */
export function renderOfficeSeatFrame(
    entry: OfficeSeatVisual,
    state: OfficeSeatState,
    tickIndex: number,
    reduced: boolean,
    preserveMovementPose: boolean,
    pcTextures: OfficePcTextures,
    statusTextures: SeatStatusTextures,
) {
    const visible = entry.character.sprite.visible
    const isRunning = visible && state.visualStatus === 'running'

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

    // 2. 좌석 상태 말풍선 표시. 유휴 좌석은 숨기고 승인 대기만 상하 움직임 적용
    if (!visible || state.visualStatus === 'idle') {
        entry.statusBubble.visible = false
    } else if (state.visualStatus === 'running') {
        entry.statusBubble.texture = statusTextures.running
        entry.statusBubble.y = entry.statusBubbleBaseY
        entry.statusBubble.visible = true
    } else if (state.visualStatus === 'waiting_approval' || state.visualStatus === 'queued') {
        entry.statusBubble.texture = statusTextures.approval
        const bobOffset = !reduced && state.visualStatus === 'waiting_approval' && tickIndex % 2 === 1 ? -1 : 0
        entry.statusBubble.y = entry.statusBubbleBaseY + bobOffset
        entry.statusBubble.visible = true
    } else {
        entry.statusBubble.texture = statusTextures.failed
        entry.statusBubble.y = entry.statusBubbleBaseY
        entry.statusBubble.visible = true
    }

    // 3. 착석 캐릭터 포즈(이동 시연 중인 끝자리는 걷기 포즈 유지)
    if (!visible || preserveMovementPose) return

    if (state.activity === 'idle') {
        entry.character.setActivity('idle', 0)
    } else {
        entry.character.setActivity(state.activity, tickIndex + entry.phaseOffset)
    }
}


/** 좌석 캐릭터 주위의 선택 또는 호버 픽셀 프레임 렌더링 */
export function drawSeatHighlight(
    target: Graphics,
    layer: Container,
    entry: OfficeSeatVisual | undefined,
    style: HighlightStyle,
) {
    target.clear()
    if (!entry?.character.sprite.visible) return

    // 16×32 캐릭터 스프라이트 외곽을 감싸는 22×30px 픽셀 코너 브래킷 프레임 좌표 계산
    const pos = layer.toLocal({ x: 0, y: 0 }, entry.seat.occupantLayer)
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
