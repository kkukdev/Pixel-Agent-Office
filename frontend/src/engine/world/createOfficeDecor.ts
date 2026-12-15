import { Assets, Container, Graphics, Rectangle, Sprite, Texture, TilingSprite } from 'pixi.js'


export interface OfficeDecorLayout {
    carpets: Container
    floorProps: Container
    wallDecor: Container
    decorBounds: Rectangle[]
    dispose: () => void
}


function createPixelRug(
    patternTexture: Texture,
    x: number,
    y: number,
    width: number,
    height: number,
    fillTint: number,
    outerBorder: number,
    innerBorder: number,
    fringeColor: number,
) {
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

    for (const texture of [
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
    ]) {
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
        options?: {
            width?: number
            height?: number
            flipX?: boolean
            collision?: Rectangle
        },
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

    // --------------------------------------------------------------------------
    // 1. 공간별 카펫 및 출입구 문틀 (바닥 레이어, 이동 충돌 없음)
    // --------------------------------------------------------------------------
    carpets.addChild(
        createPixelRug(rugPattern, 26, 76, 86, 62, 0x345b78, 0x1c2c3a, 0x8fb5d0, 0xd1e1eb),
    )
    carpets.addChild(
        createPixelRug(rugPattern, 24, 274, 126, 98, 0x5c8b91, 0x26465f, 0x9ec5c9, 0xd1e1eb),
    )
    carpets.addChild(
        createPixelRug(rugPattern, 250, 34, 76, 50, 0x345b78, 0x20374a, 0x8fb5d0, 0xd1e1eb),
    )
    carpets.addChild(
        createPixelRug(rugPattern, 442, 62, 92, 122, 0x26465f, 0x1c2c3a, 0x648daa, 0xb4ccdd),
    )
    carpets.addChild(
        createPixelRug(rugPattern, 174, 368, 122, 60, 0x6b4d46, 0x2a2024, 0xb88f76, 0xeaf1f5),
    )

    // 각 공간 출입구 문틀/문지방 장식 (A* 통로 비차단)
    placeSprite(carpets, doorThresholdV, 154, 154, { width: 12, height: 40 }) // 대표실
    placeSprite(carpets, doorThresholdV, 154, 222, { width: 12, height: 36 }) // 프로젝트실
    placeSprite(carpets, doorThresholdV, 410, 182, { width: 12, height: 36 }) // 회의실
    placeSprite(carpets, doorThresholdV, 410, 244, { width: 12, height: 36 }) // 탕비실
    placeSprite(carpets, doorThresholdH, 266, 353, { width: 76, height: 12 }) // 쇼룸 입구
    placeSprite(carpets, doorThresholdH, 266, 428, { width: 56, height: 10 }) // 하단 외벽 출구

    // --------------------------------------------------------------------------
    // 2. 대표실 (x: 16..160, y: 28..208 / 우측 통로 x: 112..154 확보)
    // --------------------------------------------------------------------------
    placeSprite(wallDecor, windowWide, 24, 8)
    placeSprite(wallDecor, largePainting, 86, -3)
    placeSprite(wallDecor, hangingPlant, 134, 4)

    placeSprite(floorProps, doubleBookshelf, 22, 26, {
        collision: new Rectangle(22, 32, 32, 20),
    })
    placeSprite(floorProps, doubleBookshelf, 56, 26, {
        collision: new Rectangle(56, 32, 32, 20),
    })

    // 대표 업무 책상 세트 (책상 상판 y: 92..103, x: 42..89)
    placeSprite(floorProps, cushionedChairFront, 58, 76)
    placeSprite(floorProps, deskFront, 40, 80, {
        width: 52,
        height: 34,
        collision: new Rectangle(40, 92, 52, 28),
    })
    placeSprite(floorProps, pcBack, 58, 80)
    placeSprite(floorProps, deskPapers, 42, 89)
    placeSprite(floorProps, coffee, 69, 94)
    placeSprite(floorProps, bin, 94, 102)

    // 대표실 하단 응접 코너
    placeSprite(floorProps, sofaSide, 20, 138, {
        collision: new Rectangle(20, 140, 16, 32),
    })
    placeSprite(floorProps, coffeeTable, 42, 144, {
        collision: new Rectangle(44, 150, 28, 22),
    })
    placeSprite(floorProps, coffee, 50, 154)
    placeSprite(floorProps, sofaFront, 40, 180, {
        width: 36,
        height: 16,
        collision: new Rectangle(40, 180, 36, 16),
    })
    placeSprite(floorProps, plant, 20, 174, {
        collision: new Rectangle(22, 184, 14, 14),
    })

    // --------------------------------------------------------------------------
    // 3. 프로젝트실 (x: 16..160, y: 208..436 / 출입구 x 160, y 222..258)
    // --------------------------------------------------------------------------
    placeSprite(wallDecor, whiteboard, 72, 188)
    placeSprite(wallDecor, clock, 120, 192)

    placeSprite(floorProps, bookshelf, 22, 212, {
        collision: new Rectangle(22, 216, 32, 14),
    })
    placeSprite(floorProps, plant2, 22, 240, {
        collision: new Rectangle(24, 250, 14, 14),
    })
    placeSprite(floorProps, bookshelf, 24, 412, {
        collision: new Rectangle(24, 416, 32, 14),
    })
    placeSprite(floorProps, plant, 136, 398, {
        collision: new Rectangle(136, 408, 14, 14),
    })
    placeSprite(floorProps, bin, 118, 414)

    // 프로젝트실 책상 위 소품 (좌/우 빈 코너)
    placeSprite(floorProps, deskPapers, 36, 300)
    placeSprite(floorProps, deskMug, 124, 317)

    // --------------------------------------------------------------------------
    // 4. 중앙 업무 공간 벽면·창문·책상 소품 (x: 160..416, y: 28..356)
    // --------------------------------------------------------------------------
    placeSprite(wallDecor, windowWide, 204, 8)
    placeSprite(wallDecor, clock, 280, 0)
    placeSprite(wallDecor, windowWide, 324, 8)
    placeSprite(wallDecor, hangingPlant, 172, 4)
    placeSprite(wallDecor, hangingPlant, 388, 4)

    // 상단 좌우 책장·화분·정수기
    placeSprite(floorProps, doubleBookshelf, 172, 26, {
        collision: new Rectangle(172, 32, 32, 20),
    })
    placeSprite(floorProps, doubleBookshelf, 372, 26, {
        collision: new Rectangle(372, 32, 32, 20),
    })
    placeSprite(floorProps, plant, 168, 96, {
        collision: new Rectangle(168, 106, 14, 14),
    })
    placeSprite(floorProps, cactus, 394, 96, {
        collision: new Rectangle(394, 106, 14, 14),
    })
    placeSprite(floorProps, plant2, 168, 286, {
        collision: new Rectangle(168, 296, 14, 14),
    })
    placeSprite(floorProps, waterCooler, 392, 316, {
        collision: new Rectangle(394, 330, 12, 16),
    })
    placeSprite(floorProps, bin, 280, 180)

    // 중앙 업무 책상 소품 (모니터·캐릭터를 가리지 않는 양쪽 코너)
    placeSprite(floorProps, deskPapers, 263, 52) // PM 좌측 코너
    placeSprite(floorProps, deskMug, 298, 52)    // PM 우측 코너
    placeSprite(floorProps, deskPapers, 214, 109)
    placeSprite(floorProps, deskMug, 346, 126)
    placeSprite(floorProps, deskMug, 248, 212)
    placeSprite(floorProps, deskPapers, 312, 226)
    placeSprite(floorProps, deskPapers, 214, 303)
    placeSprite(floorProps, deskMug, 346, 304)

    // --------------------------------------------------------------------------
    // 5. 회의실 (x: 416..560, y: 28..232 / 출입구 x 416, y 182..218)
    // --------------------------------------------------------------------------
    placeSprite(wallDecor, whiteboard, 472, 0)
    placeSprite(wallDecor, clock, 524, 0)
    placeSprite(wallDecor, smallPainting, 434, -3)

    placeSprite(floorProps, largePlant, 526, 26, {
        collision: new Rectangle(530, 44, 24, 24),
    })
    placeSprite(floorProps, smallTableSide, 536, 104, {
        collision: new Rectangle(536, 112, 16, 36),
    })
    placeSprite(floorProps, coffee, 536, 114)
    placeSprite(floorProps, pot, 536, 130)
    placeSprite(floorProps, plant2, 538, 192, {
        collision: new Rectangle(538, 202, 14, 14),
    })
    placeSprite(floorProps, bookshelf, 424, 28, {
        collision: new Rectangle(424, 32, 32, 14),
    })

    // --------------------------------------------------------------------------
    // 6. 탕비실 (x: 416..560, y: 232..436 / 출입구 x 416, y 244..280)
    // --------------------------------------------------------------------------
    placeSprite(wallDecor, smallPainting2, 464, 206)
    placeSprite(wallDecor, clock, 520, 210)

    // 정수기 + 싱크대·에스프레소 카운터 + 휴지통
    placeSprite(floorProps, waterCooler, 444, 228, {
        collision: new Rectangle(446, 242, 12, 16),
    })
    placeSprite(floorProps, pantryCounter, 470, 232, {
        collision: new Rectangle(470, 240, 48, 20),
    })
    placeSprite(floorProps, bin, 532, 242, {
        collision: new Rectangle(532, 244, 14, 14),
    })

    // 카페 테이블 2세트
    placeSprite(floorProps, woodenBench, 456, 316)
    placeSprite(floorProps, coffeeTable, 474, 306, {
        collision: new Rectangle(476, 312, 28, 22),
    })
    placeSprite(floorProps, woodenBench, 508, 316)
    placeSprite(floorProps, coffee, 482, 318)

    placeSprite(floorProps, cushionedBench, 456, 384)
    placeSprite(floorProps, coffeeTable, 474, 374, {
        collision: new Rectangle(476, 380, 28, 22),
    })
    placeSprite(floorProps, cushionedBench, 508, 384)
    placeSprite(floorProps, deskMug, 480, 382)

    placeSprite(floorProps, cactus, 424, 396, {
        collision: new Rectangle(424, 406, 14, 14),
    })
    placeSprite(floorProps, plant, 538, 396, {
        collision: new Rectangle(538, 406, 14, 14),
    })

    // 탕비실 마스코트 펫 (GitCat 앉아있는 프레임)
    const gitcatSitting = createPetTexture(gitcatSheet, 48, 0)
    placeSprite(floorProps, gitcatSitting, 426, 308)

    // --------------------------------------------------------------------------
    // 7. 쇼룸 / 라운지 (x: 160..416, y: 362..436 / 상단 개구부 266..342)
    // --------------------------------------------------------------------------
    placeSprite(wallDecor, smallPainting, 192, 342)
    placeSprite(wallDecor, smallPainting2, 224, 342)

    placeSprite(floorProps, sofaFront, 196, 374, {
        width: 44,
        height: 18,
        collision: new Rectangle(196, 374, 44, 18),
    })
    placeSprite(floorProps, coffeeTable, 202, 396, {
        collision: new Rectangle(204, 402, 28, 22),
    })
    placeSprite(floorProps, coffee, 210, 406)
    placeSprite(floorProps, bookshelf, 350, 368, {
        collision: new Rectangle(350, 372, 32, 14),
    })
    placeSprite(floorProps, largePlant, 382, 384, {
        collision: new Rectangle(386, 402, 24, 24),
    })
    placeSprite(floorProps, plant2, 166, 396, {
        collision: new Rectangle(166, 406, 14, 14),
    })

    // 쇼룸 마스코트 펫 (Claudio 앉아있는 프레임)
    const claudioSitting = createPetTexture(claudioSheet, 48, 0)
    placeSprite(floorProps, claudioSitting, 256, 392)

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
