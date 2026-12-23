import { Container, Graphics, Rectangle, Texture, TilingSprite } from 'pixi.js'


// 컴팩트 와이드스크린 오피스 맵 크기: 36칸 x 28칸, 각 칸 16px(타일 크기)
export const OFFICE_MAP_SIZE = {
    width: 576,
    height: 448,
}

export interface OfficeStructureTextures {
    floorTexture: Texture
    wallAtlas: Texture
    plainFloor: Texture
    gridFloor: Texture
    checkFloor: Texture
}

export interface OfficeStructureLayout {
    floor: TilingSprite
    roomFloors: Container
    wallShadows: Graphics
    wallFaces: Container
    wallEdges: Graphics
    floorBounds: Rectangle
    wallBounds: Rectangle[]
    dispose: () => void
}

// [왼쪽 X, 오른쪽 X, 바닥과 만나는 Y, 화면에 보이는 벽 높이]
const HORIZONTAL_WALLS = [
    [16, 560, 28, 24],   // 위쪽 외벽(24px 건축 벽면)
    [16, 266, 436, 7],   // 아래쪽 외벽 왼쪽
    [322, 560, 436, 7],  // 아래쪽 외벽 오른쪽
    [16, 160, 208, 14],  // 대표실과 프로젝트실 사이
    [416, 560, 232, 16], // 회의실과 탕비실 사이
    [160, 266, 362, 10], // 쇼룸 개구부 왼쪽
    [342, 416, 362, 10], // 쇼룸 개구부 오른쪽
] as const

// 세로 벽과 출입구 개구부: [벽 중심 X, 시작 Y, 끝 Y]
const VERTICAL_WALLS = [
    [16, 28, 436],   // 왼쪽 외벽
    [560, 28, 436],  // 오른쪽 외벽
    [160, 28, 154],  // 대표실 입구 Y = 154..194
    [160, 194, 222], // 프로젝트실 입구 Y = 222..258
    [160, 258, 436],
    [416, 28, 182],  // 회의실 입구 Y = 182..218
    [416, 218, 244], // 탕비실 입구 Y = 244..280
    [416, 280, 436],
] as const

// 방 구획의 바닥 사각형과 사용할 원본 타일·색상
const ROOM_FLOOR_PLACEMENTS = [
    // 대표실
    { left: 16, top: 28, right: 160, bottom: 208, texture: 'floorTexture', tint: 0xb68564 },
    // 프로젝트실
    { left: 16, top: 208, right: 160, bottom: 436, texture: 'gridFloor', tint: 0x8caba8 },
    // 회의실
    { left: 416, top: 28, right: 560, bottom: 232, texture: 'plainFloor', tint: 0x6f97ad },
    // 탕비실
    { left: 416, top: 232, right: 560, bottom: 436, texture: 'gridFloor', tint: 0xc2b692 },
    // 쇼룸 / 라운지
    { left: 160, top: 362, right: 416, bottom: 436, texture: 'checkFloor', tint: 0x82949d },
] as const

export const WALL_CLEARANCE = 6


/**
 * 공용 바닥, 5개 방 구획 바닥, 가로·세로 벽면, 벽 그림자 및 경로 탐색용 벽 충돌 영역 생성
 *
 * @param textures 바닥 타일과 벽 아틀라스 텍스처 묶음
 * @returns 구조 레이어 컨테이너·충돌 사각형·리소스 해제 함수
 */
export function buildOfficeStructure(textures: OfficeStructureTextures): OfficeStructureLayout {
    const { floorTexture, wallAtlas } = textures
    // 중앙 공용 바닥 타일(544 x 408)
    const floor = new TilingSprite({
        texture: floorTexture,
        width: 544,
        height: 408,
    })
    floor.position.set(16, 28)
    floor.tint = 0xbc956f

    const roomFloors = new Container()
    for (const { left, top, right, bottom, texture, tint } of ROOM_FLOOR_PLACEMENTS) {
        const roomFloor = new TilingSprite({
            texture: textures[texture],
            width: right - left,
            height: bottom - top,
        })
        roomFloor.position.set(left, top)
        roomFloor.tint = tint
        roomFloors.addChild(roomFloor)
    }

    const wallTexture = new Texture({
        source: wallAtlas.source,
        frame: new Rectangle(48, 0, 16, 32),
    })

    const wallShadows = new Graphics()
    const wallFaces = new Container()
    const wallEdges = new Graphics()

    for (const [left, right, y, height] of HORIZONTAL_WALLS) {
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

    for (const [x, top, bottom] of VERTICAL_WALLS) {
        const height = bottom - top

        wallEdges.rect(x - 4, top, 9, height).fill(0x273947)
        wallEdges.rect(x - 3, top, 6, height).fill(0x5c768c)
        wallEdges.rect(x - 2, top, 2, height).fill(0x9cb3c5)
    }

    const floorBounds = new Rectangle(floor.x, floor.y, floor.width, floor.height)
    const wallBounds = [
        ...HORIZONTAL_WALLS.map(([left, right, y, height]) =>
            new Rectangle(left, y - height, right - left, height + 2),
        ),
        ...VERTICAL_WALLS.map(([x, top, bottom]) =>
            new Rectangle(x - 4, top, 9, bottom - top),
        ),
    ].map((wall) => wall.pad(WALL_CLEARANCE))

    return {
        floor,
        roomFloors,
        wallShadows,
        wallFaces,
        wallEdges,
        floorBounds,
        wallBounds,
        dispose: () => {
            wallTexture.destroy()
        },
    }
}
