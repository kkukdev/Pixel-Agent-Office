import { Container, Graphics, Rectangle, Sprite, Texture, TilingSprite } from 'pixi.js'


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
 * @param x 러그 좌상단 X 좌표(px)
 * @param y 러그 좌상단 Y 좌표(px)
 * @param width 러그 전체 너비(px)
 * @param height 러그 전체 높이(px)
 * @param fillTint 내부 표면 틴트 색상
 * @param outerBorder 바깥 테두리 색상
 * @param innerBorder 안쪽 테두리 색상
 * @param fringeColor 좌우 프린지 장식 색상
 * @returns 러그 픽셀 그래픽·타일링 컨테이너
 */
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


/**
 * 공간별 카펫 및 출입구 문틀/문지방 배치(바닥 레이어, 이동 충돌 없음)
 *
 * @param ctx 소품 배치 컨텍스트
 * @param textures 로드된 소품 텍스처 묶음
 */
export function placeOfficeCarpetsAndThresholds(
    ctx: DecorPlacementContext,
    textures: OfficeDecorTextures,
) {
    const { carpets, placeSprite } = ctx

    carpets.addChild(
        createPixelRug(textures.rugPattern, 26, 76, 86, 62, 0x345b78, 0x1c2c3a, 0x8fb5d0, 0xd1e1eb),
    )
    carpets.addChild(
        createPixelRug(textures.rugPattern, 24, 274, 126, 98, 0x5c8b91, 0x26465f, 0x9ec5c9, 0xd1e1eb),
    )
    carpets.addChild(
        createPixelRug(textures.rugPattern, 250, 34, 76, 50, 0x345b78, 0x20374a, 0x8fb5d0, 0xd1e1eb),
    )
    carpets.addChild(
        createPixelRug(textures.rugPattern, 442, 62, 92, 122, 0x26465f, 0x1c2c3a, 0x648daa, 0xb4ccdd),
    )
    carpets.addChild(
        createPixelRug(textures.rugPattern, 174, 368, 122, 60, 0x6b4d46, 0x2a2024, 0xb88f76, 0xeaf1f5),
    )

    // 각 공간 출입구 문틀/문지방 장식(A* 통로 비차단)
    placeSprite(carpets, textures.doorThresholdV, 154, 154, { width: 12, height: 40 }) // 대표실
    placeSprite(carpets, textures.doorThresholdV, 154, 222, { width: 12, height: 36 }) // 프로젝트실
    placeSprite(carpets, textures.doorThresholdV, 410, 182, { width: 12, height: 36 }) // 회의실
    placeSprite(carpets, textures.doorThresholdV, 410, 244, { width: 12, height: 36 }) // 탕비실
    placeSprite(carpets, textures.doorThresholdH, 266, 353, { width: 76, height: 12 }) // 쇼룸 입구
    placeSprite(carpets, textures.doorThresholdH, 266, 428, { width: 56, height: 10 }) // 하단 외벽 출구
}


/**
 * 대표실(x: 16..160, y: 28..208) 벽면 장식·책장·업무 책상·응접 코너 배치
 *
 * @param ctx 소품 배치 컨텍스트
 * @param textures 로드된 소품 텍스처 묶음
 */
export function placeExecutiveRoomDecor(
    ctx: DecorPlacementContext,
    textures: OfficeDecorTextures,
) {
    const { floorProps, wallDecor, placeSprite } = ctx

    placeSprite(wallDecor, textures.windowWide, 24, 8)
    placeSprite(wallDecor, textures.largePainting, 86, -3)
    placeSprite(wallDecor, textures.hangingPlant, 134, 4)

    placeSprite(floorProps, textures.doubleBookshelf, 22, 26, {
        collision: new Rectangle(22, 32, 32, 20),
    })
    placeSprite(floorProps, textures.doubleBookshelf, 56, 26, {
        collision: new Rectangle(56, 32, 32, 20),
    })

    // 대표 업무 책상 세트(책상 상판 y: 92..103, x: 42..89)
    placeSprite(floorProps, textures.cushionedChairFront, 58, 76)
    placeSprite(floorProps, textures.deskFront, 40, 80, {
        width: 52,
        height: 34,
        collision: new Rectangle(40, 92, 52, 28),
    })
    placeSprite(floorProps, textures.pcBack, 58, 80)
    placeSprite(floorProps, textures.deskPapers, 42, 89)
    placeSprite(floorProps, textures.coffee, 69, 94)
    placeSprite(floorProps, textures.bin, 94, 102)

    // 대표실 하단 응접 코너
    placeSprite(floorProps, textures.sofaSide, 20, 138, {
        collision: new Rectangle(20, 140, 16, 32),
    })
    placeSprite(floorProps, textures.coffeeTable, 42, 144, {
        collision: new Rectangle(44, 150, 28, 22),
    })
    placeSprite(floorProps, textures.coffee, 50, 154)
    placeSprite(floorProps, textures.sofaFront, 40, 180, {
        width: 36,
        height: 16,
        collision: new Rectangle(40, 180, 36, 16),
    })
    placeSprite(floorProps, textures.plant, 20, 174, {
        collision: new Rectangle(22, 184, 14, 14),
    })
}


/**
 * 프로젝트실(x: 16..160, y: 208..436) 화이트보드·책장·화분·책상 위 소품 배치
 *
 * @param ctx 소품 배치 컨텍스트
 * @param textures 로드된 소품 텍스처 묶음
 */
export function placeProjectRoomDecor(
    ctx: DecorPlacementContext,
    textures: OfficeDecorTextures,
) {
    const { floorProps, wallDecor, placeSprite } = ctx

    placeSprite(wallDecor, textures.whiteboard, 72, 188)
    placeSprite(wallDecor, textures.clock, 120, 192)

    placeSprite(floorProps, textures.bookshelf, 22, 212, {
        collision: new Rectangle(22, 216, 32, 14),
    })
    placeSprite(floorProps, textures.plant2, 22, 240, {
        collision: new Rectangle(24, 250, 14, 14),
    })
    placeSprite(floorProps, textures.bookshelf, 24, 412, {
        collision: new Rectangle(24, 416, 32, 14),
    })
    placeSprite(floorProps, textures.plant, 136, 398, {
        collision: new Rectangle(136, 408, 14, 14),
    })
    placeSprite(floorProps, textures.bin, 118, 414)

    // 프로젝트실 책상 위 소품(좌/우 빈 코너)
    placeSprite(floorProps, textures.deskPapers, 36, 300)
    placeSprite(floorProps, textures.deskMug, 124, 317)
}


/**
 * 중앙 업무 공간(x: 160..416, y: 28..356) 창문·책장·화분·정수기·책상 위 소품 배치
 *
 * @param ctx 소품 배치 컨텍스트
 * @param textures 로드된 소품 텍스처 묶음
 */
export function placeCentralWorkAreaDecor(
    ctx: DecorPlacementContext,
    textures: OfficeDecorTextures,
) {
    const { floorProps, wallDecor, placeSprite } = ctx

    placeSprite(wallDecor, textures.windowWide, 204, 8)
    placeSprite(wallDecor, textures.clock, 280, 0)
    placeSprite(wallDecor, textures.windowWide, 324, 8)
    placeSprite(wallDecor, textures.hangingPlant, 172, 4)
    placeSprite(wallDecor, textures.hangingPlant, 388, 4)

    // 상단 좌우 책장·화분·정수기
    placeSprite(floorProps, textures.doubleBookshelf, 172, 26, {
        collision: new Rectangle(172, 32, 32, 20),
    })
    placeSprite(floorProps, textures.doubleBookshelf, 372, 26, {
        collision: new Rectangle(372, 32, 32, 20),
    })
    placeSprite(floorProps, textures.plant, 168, 96, {
        collision: new Rectangle(168, 106, 14, 14),
    })
    placeSprite(floorProps, textures.cactus, 394, 96, {
        collision: new Rectangle(394, 106, 14, 14),
    })
    placeSprite(floorProps, textures.plant2, 168, 286, {
        collision: new Rectangle(168, 296, 14, 14),
    })
    placeSprite(floorProps, textures.waterCooler, 392, 316, {
        collision: new Rectangle(394, 330, 12, 16),
    })
    placeSprite(floorProps, textures.bin, 280, 180)

    // 중앙 업무 책상 소품(모니터·캐릭터를 가리지 않는 양쪽 코너)
    placeSprite(floorProps, textures.deskPapers, 263, 52) // PM 좌측 코너
    placeSprite(floorProps, textures.deskMug, 298, 52)    // PM 우측 코너
    placeSprite(floorProps, textures.deskPapers, 214, 109)
    placeSprite(floorProps, textures.deskMug, 346, 126)
    placeSprite(floorProps, textures.deskMug, 248, 212)
    placeSprite(floorProps, textures.deskPapers, 312, 226)
    placeSprite(floorProps, textures.deskPapers, 214, 303)
    placeSprite(floorProps, textures.deskMug, 346, 304)
}


/**
 * 회의실(x: 416..560, y: 28..232) 화이트보드·사이드 테이블·화분·책장 배치
 *
 * @param ctx 소품 배치 컨텍스트
 * @param textures 로드된 소품 텍스처 묶음
 */
export function placeMeetingRoomDecor(
    ctx: DecorPlacementContext,
    textures: OfficeDecorTextures,
) {
    const { floorProps, wallDecor, placeSprite } = ctx

    placeSprite(wallDecor, textures.whiteboard, 472, 0)
    placeSprite(wallDecor, textures.clock, 524, 0)
    placeSprite(wallDecor, textures.smallPainting, 434, -3)

    placeSprite(floorProps, textures.largePlant, 526, 26, {
        collision: new Rectangle(530, 44, 24, 24),
    })
    placeSprite(floorProps, textures.smallTableSide, 536, 104, {
        collision: new Rectangle(536, 112, 16, 36),
    })
    placeSprite(floorProps, textures.coffee, 536, 114)
    placeSprite(floorProps, textures.pot, 536, 130)
    placeSprite(floorProps, textures.plant2, 538, 192, {
        collision: new Rectangle(538, 202, 14, 14),
    })
    placeSprite(floorProps, textures.bookshelf, 424, 28, {
        collision: new Rectangle(424, 32, 32, 14),
    })
}


/**
 * 탕비실(x: 416..560, y: 232..436) 카운터·정수기·카페 테이블·마스코트 GitCat 배치
 *
 * @param ctx 소품 배치 컨텍스트
 * @param textures 로드된 소품 텍스처 묶음
 */
export function placePantryDecor(
    ctx: DecorPlacementContext,
    textures: OfficeDecorTextures,
) {
    const { floorProps, wallDecor, placeSprite, createPetTexture } = ctx

    placeSprite(wallDecor, textures.smallPainting2, 464, 206)
    placeSprite(wallDecor, textures.clock, 520, 210)

    // 정수기 + 싱크대·에스프레소 카운터 + 휴지통
    placeSprite(floorProps, textures.waterCooler, 444, 228, {
        collision: new Rectangle(446, 242, 12, 16),
    })
    placeSprite(floorProps, textures.pantryCounter, 470, 232, {
        collision: new Rectangle(470, 240, 48, 20),
    })
    placeSprite(floorProps, textures.bin, 532, 242, {
        collision: new Rectangle(532, 244, 14, 14),
    })

    // 카페 테이블 2세트
    placeSprite(floorProps, textures.woodenBench, 456, 316)
    placeSprite(floorProps, textures.coffeeTable, 474, 306, {
        collision: new Rectangle(476, 312, 28, 22),
    })
    placeSprite(floorProps, textures.woodenBench, 508, 316)
    placeSprite(floorProps, textures.coffee, 482, 318)

    placeSprite(floorProps, textures.cushionedBench, 456, 384)
    placeSprite(floorProps, textures.coffeeTable, 474, 374, {
        collision: new Rectangle(476, 380, 28, 22),
    })
    placeSprite(floorProps, textures.cushionedBench, 508, 384)
    placeSprite(floorProps, textures.deskMug, 480, 382)

    placeSprite(floorProps, textures.cactus, 424, 396, {
        collision: new Rectangle(424, 406, 14, 14),
    })
    placeSprite(floorProps, textures.plant, 538, 396, {
        collision: new Rectangle(538, 406, 14, 14),
    })

    // 탕비실 마스코트 펫(GitCat 앉아있는 프레임)
    const gitcatSitting = createPetTexture(textures.gitcatSheet, 48, 0)
    placeSprite(floorProps, gitcatSitting, 426, 308)
}


/**
 * 쇼룸/라운지(x: 160..416, y: 362..436) 소파·책장·화분·마스코트 Claudio 배치
 *
 * @param ctx 소품 배치 컨텍스트
 * @param textures 로드된 소품 텍스처 묶음
 */
export function placeShowroomDecor(
    ctx: DecorPlacementContext,
    textures: OfficeDecorTextures,
) {
    const { floorProps, wallDecor, placeSprite, createPetTexture } = ctx

    placeSprite(wallDecor, textures.smallPainting, 192, 342)
    placeSprite(wallDecor, textures.smallPainting2, 224, 342)

    placeSprite(floorProps, textures.sofaFront, 196, 374, {
        width: 44,
        height: 18,
        collision: new Rectangle(196, 374, 44, 18),
    })
    placeSprite(floorProps, textures.coffeeTable, 202, 396, {
        collision: new Rectangle(204, 402, 28, 22),
    })
    placeSprite(floorProps, textures.coffee, 210, 406)
    placeSprite(floorProps, textures.bookshelf, 350, 368, {
        collision: new Rectangle(350, 372, 32, 14),
    })
    placeSprite(floorProps, textures.largePlant, 382, 384, {
        collision: new Rectangle(386, 402, 24, 24),
    })
    placeSprite(floorProps, textures.plant2, 166, 396, {
        collision: new Rectangle(166, 406, 14, 14),
    })

    // 쇼룸 마스코트 펫(Claudio 앉아있는 프레임)
    const claudioSitting = createPetTexture(textures.claudioSheet, 48, 0)
    placeSprite(floorProps, claudioSitting, 256, 392)
}
