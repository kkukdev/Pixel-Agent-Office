import { Assets, Container, Rectangle, Sprite, Texture } from 'pixi.js'

import {
    placeCentralWorkAreaDecor,
    placeExecutiveRoomDecor,
    placeMeetingRoomDecor,
    placeOfficeCarpetsAndThresholds,
    placePantryDecor,
    placeProjectRoomDecor,
    placeShowroomDecor,
    type DecorPlacementContext,
    type DecorSpriteOptions,
    type OfficeDecorTextures,
} from './officeDecorRooms'


export interface OfficeDecorLayout {
    carpets: Container
    floorProps: Container
    wallDecor: Container
    decorBounds: Rectangle[]
    dispose: () => void
}


/**
 * 오피스 전역 카펫·문지방·바닥 소품·벽면 장식 텍스처 로드 및 구역별 배치 레이어 생성
 *
 * @returns 카펫·바닥 소품·벽면 장식 컨테이너, 충돌 영역 목록 및 동적 텍스처 해제 함수
 */
export async function createOfficeDecor(): Promise<OfficeDecorLayout> {
    const base = `${import.meta.env.BASE_URL}assets/`

    const [
        rugPattern,
        deskFront,
        pcBack,
        cushionedChairFront,
        doubleBookshelf,
        bookshelf,
        sofaFront,
        sofaSide,
        coffeeTable,
        smallTableSide,
        whiteboard,
        clock,
        largePainting,
        smallPainting,
        smallPainting2,
        largePlant,
        plant,
        plant2,
        cactus,
        hangingPlant,
        coffee,
        pot,
        woodenBench,
        cushionedBench,
        bin,
        gitcatSheet,
        claudioSheet,
        windowWide,
        doorThresholdV,
        doorThresholdH,
        pantryCounter,
        waterCooler,
        deskPapers,
        deskMug,
    ] = await Promise.all([
        Assets.load<Texture>(`${base}floors/floor_0.png`),
        Assets.load<Texture>(`${base}furniture/DESK/DESK_FRONT.png`),
        Assets.load<Texture>(`${base}furniture/PC/PC_BACK.png`),
        Assets.load<Texture>(`${base}furniture/CUSHIONED_CHAIR/CUSHIONED_CHAIR_FRONT.png`),
        Assets.load<Texture>(`${base}furniture/DOUBLE_BOOKSHELF/DOUBLE_BOOKSHELF.png`),
        Assets.load<Texture>(`${base}furniture/BOOKSHELF/BOOKSHELF.png`),
        Assets.load<Texture>(`${base}furniture/SOFA/SOFA_FRONT.png`),
        Assets.load<Texture>(`${base}furniture/SOFA/SOFA_SIDE.png`),
        Assets.load<Texture>(`${base}furniture/COFFEE_TABLE/COFFEE_TABLE.png`),
        Assets.load<Texture>(`${base}furniture/SMALL_TABLE/SMALL_TABLE_SIDE.png`),
        Assets.load<Texture>(`${base}furniture/WHITEBOARD/WHITEBOARD.png`),
        Assets.load<Texture>(`${base}furniture/CLOCK/CLOCK.png`),
        Assets.load<Texture>(`${base}furniture/LARGE_PAINTING/LARGE_PAINTING.png`),
        Assets.load<Texture>(`${base}furniture/SMALL_PAINTING/SMALL_PAINTING.png`),
        Assets.load<Texture>(`${base}furniture/SMALL_PAINTING_2/SMALL_PAINTING_2.png`),
        Assets.load<Texture>(`${base}furniture/LARGE_PLANT/LARGE_PLANT.png`),
        Assets.load<Texture>(`${base}furniture/PLANT/PLANT.png`),
        Assets.load<Texture>(`${base}furniture/PLANT_2/PLANT_2.png`),
        Assets.load<Texture>(`${base}furniture/CACTUS/CACTUS.png`),
        Assets.load<Texture>(`${base}furniture/HANGING_PLANT/HANGING_PLANT.png`),
        Assets.load<Texture>(`${base}furniture/COFFEE/COFFEE.png`),
        Assets.load<Texture>(`${base}furniture/POT/POT.png`),
        Assets.load<Texture>(`${base}furniture/WOODEN_BENCH/WOODEN_BENCH.png`),
        Assets.load<Texture>(`${base}furniture/CUSHIONED_BENCH/CUSHIONED_BENCH.png`),
        Assets.load<Texture>(`${base}furniture/BIN/BIN.png`),
        Assets.load<Texture>(`${base}pets/gitcat/pet.png`),
        Assets.load<Texture>(`${base}pets/claudio/pet.png`),
        Assets.load<Texture>(`${base}custom/window_wide.png`),
        Assets.load<Texture>(`${base}custom/door_threshold_v.png`),
        Assets.load<Texture>(`${base}custom/door_threshold_h.png`),
        Assets.load<Texture>(`${base}custom/pantry_counter.png`),
        Assets.load<Texture>(`${base}custom/water_cooler.png`),
        Assets.load<Texture>(`${base}custom/desk_papers.png`),
        Assets.load<Texture>(`${base}custom/desk_mug.png`),
    ])

    const textures: OfficeDecorTextures = {
        rugPattern,
        deskFront,
        pcBack,
        cushionedChairFront,
        doubleBookshelf,
        bookshelf,
        sofaFront,
        sofaSide,
        coffeeTable,
        smallTableSide,
        whiteboard,
        clock,
        largePainting,
        smallPainting,
        smallPainting2,
        largePlant,
        plant,
        plant2,
        cactus,
        hangingPlant,
        coffee,
        pot,
        woodenBench,
        cushionedBench,
        bin,
        gitcatSheet,
        claudioSheet,
        windowWide,
        doorThresholdV,
        doorThresholdH,
        pantryCounter,
        waterCooler,
        deskPapers,
        deskMug,
    }

    for (const texture of Object.values(textures)) {
        texture.source.scaleMode = 'nearest'
    }

    const carpets = new Container()
    const floorProps = new Container()
    const wallDecor = new Container()
    const decorBounds: Rectangle[] = []
    const ownedTextures: Texture[] = []

    function placeSprite(
        parent: Container,
        texture: Texture,
        x: number,
        y: number,
        options?: DecorSpriteOptions,
    ) {
        const sprite = new Sprite(texture)
        if (options?.width !== undefined) sprite.width = options.width
        if (options?.height !== undefined) sprite.height = options.height
        if (options?.flipX) {
            sprite.scale.x *= -1
            sprite.position.set(x + sprite.width, y)
        } else {
            sprite.position.set(x, y)
        }
        parent.addChild(sprite)
        if (options?.collision) decorBounds.push(options.collision)
        return sprite
    }

    function createPetTexture(sheet: Texture, frameX: number, frameY: number) {
        const texture = new Texture({
            source: sheet.source,
            frame: new Rectangle(frameX, frameY, 16, 32),
        })
        ownedTextures.push(texture)
        return texture
    }

    const placementContext: DecorPlacementContext = {
        carpets,
        floorProps,
        wallDecor,
        placeSprite,
        createPetTexture,
    }

    placeOfficeCarpetsAndThresholds(placementContext, textures)
    placeExecutiveRoomDecor(placementContext, textures)
    placeProjectRoomDecor(placementContext, textures)
    placeCentralWorkAreaDecor(placementContext, textures)
    placeMeetingRoomDecor(placementContext, textures)
    placePantryDecor(placementContext, textures)
    placeShowroomDecor(placementContext, textures)

    return {
        carpets,
        floorProps,
        wallDecor,
        decorBounds,
        dispose: () => {
            for (const texture of ownedTextures) {
                texture.destroy()
            }
        },
    }
}
