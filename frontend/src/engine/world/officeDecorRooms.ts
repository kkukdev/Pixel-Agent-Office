import { Container, Graphics, Rectangle, type Sprite, type Texture, TilingSprite } from 'pixi.js'

import {
    OFFICE_DECOR_PLACEMENTS,
    OFFICE_RUG_PLACEMENTS,
    type DecorSpritePlacement,
    type OfficeRugPlacement,
} from './officeDecorPlacements'


export interface DecorSpriteOptions {
    width?: number
    height?: number
    flipX?: boolean
    collision?: Rectangle
}

export interface DecorPlacementContext {
    carpets: Container
    floorProps: Container
    wallDecor: Container
    placeSprite: (
        parent: Container,
        texture: Texture,
        x: number,
        y: number,
        options?: DecorSpriteOptions,
    ) => Sprite
    createPetTexture: (sheet: Texture, frameX: number, frameY: number) => Texture
}

export interface OfficeDecorTextures {
    rugPattern: Texture
    deskFront: Texture
    pcBack: Texture
    cushionedChairFront: Texture
    doubleBookshelf: Texture
    bookshelf: Texture
    sofaFront: Texture
    sofaSide: Texture
    coffeeTable: Texture
    smallTableSide: Texture
    whiteboard: Texture
    clock: Texture
    largePainting: Texture
    smallPainting: Texture
    smallPainting2: Texture
    largePlant: Texture
    plant: Texture
    plant2: Texture
    cactus: Texture
    hangingPlant: Texture
    coffee: Texture
    pot: Texture
    woodenBench: Texture
    cushionedBench: Texture
    bin: Texture
    gitcatSheet: Texture
    claudioSheet: Texture
    windowWide: Texture
    doorThresholdV: Texture
    doorThresholdH: Texture
    pantryCounter: Texture
    waterCooler: Texture
    deskPapers: Texture
    deskMug: Texture
}


/**
 * 픽셀 프린지와 이중 테두리가 포함된 바닥 러그 컨테이너 생성
 *
 * @param patternTexture 내부 표면 타일링 텍스처
 * @param placement 러그 위치·크기와 표면·테두리 색상
 * @returns 러그 픽셀 그래픽·타일링 컨테이너
 */
function createPixelRug(patternTexture: Texture, placement: OfficeRugPlacement) {
    const { x, y, width, height, fillTint, outerBorder, innerBorder, fringeColor } = placement
    const rug = new Container()
    rug.position.set(x, y)

    const frame = new Graphics()
    for (let py = 3; py < height - 3; py += 4) {
        frame.rect(-2, py, 2, 2).fill(fringeColor)
        frame.rect(width, py, 2, 2).fill(fringeColor)
    }

    frame.rect(0, 0, width, height).fill(outerBorder)
    frame.rect(2, 2, width - 4, height - 4).fill(innerBorder)

    const surface = new TilingSprite({
        texture: patternTexture,
        width: width - 8,
        height: height - 8,
    })
    surface.position.set(4, 4)
    surface.tint = fillTint

    rug.addChild(frame, surface)
    return rug
}


/** 러그와 방별 소품을 선언된 순서로 생성하고 지정한 레이어와 충돌 정보에 연결 */
export function placeOfficeRoomDecor(ctx: DecorPlacementContext, textures: OfficeDecorTextures) {
    for (const rug of OFFICE_RUG_PLACEMENTS) {
        ctx.carpets.addChild(createPixelRug(textures.rugPattern, rug))
    }

    const placements: readonly DecorSpritePlacement<keyof OfficeDecorTextures>[] = OFFICE_DECOR_PLACEMENTS
    for (const { layer, texture, x, y, width, height, collision, frame } of placements) {
        const sheet = textures[texture]
        const placedTexture = frame ? ctx.createPetTexture(sheet, ...frame) : sheet
        ctx.placeSprite(ctx[layer], placedTexture, x, y, {
            width,
            height,
            collision: collision ? new Rectangle(...collision) : undefined,
        })
    }
}
