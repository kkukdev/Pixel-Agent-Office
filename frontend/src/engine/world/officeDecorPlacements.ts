/** 방별 러그·장식·소품의 레이어와 배치 좌표 및 충돌 범위 */

export interface OfficeRugPlacement {
    x: number
    y: number
    width: number
    height: number
    fillTint: number
    outerBorder: number
    innerBorder: number
    fringeColor: number
}

export interface DecorSpritePlacement<TextureName extends string = string> {
    layer: 'carpets' | 'floorProps' | 'wallDecor'
    texture: TextureName
    x: number
    y: number
    width?: number
    height?: number
    /** 이동 충돌로 등록할 사각형의 좌상단과 크기 */
    collision?: readonly [x: number, y: number, width: number, height: number]
    /** 펫 시트에서 사용할 16×32 프레임의 시작 좌표 */
    frame?: readonly [x: number, y: number]
}

export const OFFICE_RUG_PLACEMENTS: readonly OfficeRugPlacement[] = [
    { x: 26, y: 76, width: 86, height: 62, fillTint: 0x345b78, outerBorder: 0x1c2c3a, innerBorder: 0x8fb5d0, fringeColor: 0xd1e1eb },
    { x: 24, y: 274, width: 126, height: 98, fillTint: 0x5c8b91, outerBorder: 0x26465f, innerBorder: 0x9ec5c9, fringeColor: 0xd1e1eb },
    { x: 250, y: 34, width: 76, height: 50, fillTint: 0x345b78, outerBorder: 0x20374a, innerBorder: 0x8fb5d0, fringeColor: 0xd1e1eb },
    { x: 442, y: 62, width: 92, height: 122, fillTint: 0x26465f, outerBorder: 0x1c2c3a, innerBorder: 0x648daa, fringeColor: 0xb4ccdd },
    { x: 174, y: 368, width: 122, height: 60, fillTint: 0x6b4d46, outerBorder: 0x2a2024, innerBorder: 0xb88f76, fringeColor: 0xeaf1f5 },
]

/** 기존 방·레이어 삽입 순서를 유지한 소품 목록 */
export const OFFICE_DECOR_PLACEMENTS = [
    // 출입구 문지방은 시각 장식으로만 사용
    { layer: 'carpets', texture: 'doorThresholdV', x: 154, y: 154, width: 12, height: 40 }, // 대표실
    { layer: 'carpets', texture: 'doorThresholdV', x: 154, y: 222, width: 12, height: 36 }, // 프로젝트실
    { layer: 'carpets', texture: 'doorThresholdV', x: 410, y: 182, width: 12, height: 36 }, // 회의실
    { layer: 'carpets', texture: 'doorThresholdV', x: 410, y: 244, width: 12, height: 36 }, // 탕비실
    { layer: 'carpets', texture: 'doorThresholdH', x: 266, y: 353, width: 76, height: 12 }, // 쇼룸 입구
    { layer: 'carpets', texture: 'doorThresholdH', x: 266, y: 428, width: 56, height: 10 }, // 하단 외벽 출구

    // 대표실
    { layer: 'wallDecor', texture: 'windowWide', x: 24, y: 8 },
    { layer: 'wallDecor', texture: 'largePainting', x: 86, y: -3 },
    { layer: 'wallDecor', texture: 'hangingPlant', x: 134, y: 4 },
    { layer: 'floorProps', texture: 'doubleBookshelf', x: 22, y: 26, collision: [22, 32, 32, 20] },
    { layer: 'floorProps', texture: 'doubleBookshelf', x: 56, y: 26, collision: [56, 32, 32, 20] },
    // 대표 업무 책상 세트(책상 상판 y: 92..103, x: 42..89)
    { layer: 'floorProps', texture: 'cushionedChairFront', x: 58, y: 76 },
    { layer: 'floorProps', texture: 'deskFront', x: 40, y: 80, width: 52, height: 34, collision: [40, 92, 52, 28] },
    { layer: 'floorProps', texture: 'pcBack', x: 58, y: 80 },
    { layer: 'floorProps', texture: 'deskPapers', x: 42, y: 89 },
    { layer: 'floorProps', texture: 'coffee', x: 69, y: 94 },
    { layer: 'floorProps', texture: 'bin', x: 94, y: 102 },
    // 대표실 하단 응접 코너
    { layer: 'floorProps', texture: 'sofaSide', x: 20, y: 138, collision: [20, 140, 16, 32] },
    { layer: 'floorProps', texture: 'coffeeTable', x: 42, y: 144, collision: [44, 150, 28, 22] },
    { layer: 'floorProps', texture: 'coffee', x: 50, y: 154 },
    { layer: 'floorProps', texture: 'sofaFront', x: 40, y: 180, width: 36, height: 16, collision: [40, 180, 36, 16] },
    { layer: 'floorProps', texture: 'plant', x: 20, y: 174, collision: [22, 184, 14, 14] },

    // 프로젝트실
    { layer: 'wallDecor', texture: 'whiteboard', x: 72, y: 188 },
    { layer: 'wallDecor', texture: 'clock', x: 120, y: 192 },
    { layer: 'floorProps', texture: 'bookshelf', x: 22, y: 212, collision: [22, 216, 32, 14] },
    { layer: 'floorProps', texture: 'plant2', x: 22, y: 240, collision: [24, 250, 14, 14] },
    { layer: 'floorProps', texture: 'bookshelf', x: 24, y: 412, collision: [24, 416, 32, 14] },
    { layer: 'floorProps', texture: 'plant', x: 136, y: 398, collision: [136, 408, 14, 14] },
    { layer: 'floorProps', texture: 'bin', x: 118, y: 414 },
    // 프로젝트실 책상 위 소품(좌/우 빈 코너)
    { layer: 'floorProps', texture: 'deskPapers', x: 36, y: 300 },
    { layer: 'floorProps', texture: 'deskMug', x: 124, y: 317 },

    // 중앙 업무 공간
    { layer: 'wallDecor', texture: 'windowWide', x: 204, y: 8 },
    { layer: 'wallDecor', texture: 'clock', x: 280, y: 0 },
    { layer: 'wallDecor', texture: 'windowWide', x: 324, y: 8 },
    { layer: 'wallDecor', texture: 'hangingPlant', x: 172, y: 4 },
    { layer: 'wallDecor', texture: 'hangingPlant', x: 388, y: 4 },
    // 상단 좌우 책장·화분·정수기
    { layer: 'floorProps', texture: 'doubleBookshelf', x: 172, y: 26, collision: [172, 32, 32, 20] },
    { layer: 'floorProps', texture: 'doubleBookshelf', x: 372, y: 26, collision: [372, 32, 32, 20] },
    { layer: 'floorProps', texture: 'plant', x: 168, y: 96, collision: [168, 106, 14, 14] },
    { layer: 'floorProps', texture: 'cactus', x: 394, y: 96, collision: [394, 106, 14, 14] },
    { layer: 'floorProps', texture: 'plant2', x: 168, y: 286, collision: [168, 296, 14, 14] },
    { layer: 'floorProps', texture: 'waterCooler', x: 392, y: 316, collision: [394, 330, 12, 16] },
    { layer: 'floorProps', texture: 'bin', x: 280, y: 180 },
    // 중앙 업무 책상 소품(모니터·캐릭터를 가리지 않는 양쪽 코너)
    { layer: 'floorProps', texture: 'deskPapers', x: 263, y: 52 }, // PM 좌측 코너
    { layer: 'floorProps', texture: 'deskMug', x: 298, y: 52 }, // PM 우측 코너
    { layer: 'floorProps', texture: 'deskPapers', x: 214, y: 109 },
    { layer: 'floorProps', texture: 'deskMug', x: 346, y: 126 },
    { layer: 'floorProps', texture: 'deskMug', x: 248, y: 212 },
    { layer: 'floorProps', texture: 'deskPapers', x: 312, y: 226 },
    { layer: 'floorProps', texture: 'deskPapers', x: 214, y: 303 },
    { layer: 'floorProps', texture: 'deskMug', x: 346, y: 304 },

    // 회의실
    { layer: 'wallDecor', texture: 'whiteboard', x: 472, y: 0 },
    { layer: 'wallDecor', texture: 'clock', x: 524, y: 0 },
    { layer: 'wallDecor', texture: 'smallPainting', x: 434, y: -3 },
    { layer: 'floorProps', texture: 'largePlant', x: 526, y: 26, collision: [530, 44, 24, 24] },
    { layer: 'floorProps', texture: 'smallTableSide', x: 536, y: 104, collision: [536, 112, 16, 36] },
    { layer: 'floorProps', texture: 'coffee', x: 536, y: 114 },
    { layer: 'floorProps', texture: 'pot', x: 536, y: 130 },
    { layer: 'floorProps', texture: 'plant2', x: 538, y: 192, collision: [538, 202, 14, 14] },
    { layer: 'floorProps', texture: 'bookshelf', x: 424, y: 28, collision: [424, 32, 32, 14] },

    // 탕비실
    { layer: 'wallDecor', texture: 'smallPainting2', x: 464, y: 206 },
    { layer: 'wallDecor', texture: 'clock', x: 520, y: 210 },
    // 정수기 + 싱크대·에스프레소 카운터 + 휴지통
    { layer: 'floorProps', texture: 'waterCooler', x: 444, y: 228, collision: [446, 242, 12, 16] },
    { layer: 'floorProps', texture: 'pantryCounter', x: 470, y: 232, collision: [470, 240, 48, 20] },
    { layer: 'floorProps', texture: 'bin', x: 532, y: 242, collision: [532, 244, 14, 14] },
    // 카페 테이블 2세트
    { layer: 'floorProps', texture: 'woodenBench', x: 456, y: 316 },
    { layer: 'floorProps', texture: 'coffeeTable', x: 474, y: 306, collision: [476, 312, 28, 22] },
    { layer: 'floorProps', texture: 'woodenBench', x: 508, y: 316 },
    { layer: 'floorProps', texture: 'coffee', x: 482, y: 318 },
    { layer: 'floorProps', texture: 'cushionedBench', x: 456, y: 384 },
    { layer: 'floorProps', texture: 'coffeeTable', x: 474, y: 374, collision: [476, 380, 28, 22] },
    { layer: 'floorProps', texture: 'cushionedBench', x: 508, y: 384 },
    { layer: 'floorProps', texture: 'deskMug', x: 480, y: 382 },
    { layer: 'floorProps', texture: 'cactus', x: 424, y: 396, collision: [424, 406, 14, 14] },
    { layer: 'floorProps', texture: 'plant', x: 538, y: 396, collision: [538, 406, 14, 14] },
    // 탕비실 마스코트 펫(GitCat 앉아있는 프레임)
    { layer: 'floorProps', texture: 'gitcatSheet', x: 426, y: 308, frame: [48, 0] },

    // 쇼룸
    { layer: 'wallDecor', texture: 'smallPainting', x: 192, y: 342 },
    { layer: 'wallDecor', texture: 'smallPainting2', x: 224, y: 342 },
    { layer: 'floorProps', texture: 'sofaFront', x: 196, y: 374, width: 44, height: 18, collision: [196, 374, 44, 18] },
    { layer: 'floorProps', texture: 'coffeeTable', x: 202, y: 396, collision: [204, 402, 28, 22] },
    { layer: 'floorProps', texture: 'coffee', x: 210, y: 406 },
    { layer: 'floorProps', texture: 'bookshelf', x: 350, y: 368, collision: [350, 372, 32, 14] },
    { layer: 'floorProps', texture: 'largePlant', x: 382, y: 384, collision: [386, 402, 24, 24] },
    { layer: 'floorProps', texture: 'plant2', x: 166, y: 396, collision: [166, 406, 14, 14] },
    // 쇼룸 마스코트 펫(Claudio 앉아있는 프레임)
    { layer: 'floorProps', texture: 'claudioSheet', x: 256, y: 392, frame: [48, 0] },
] as const satisfies readonly DecorSpritePlacement[]
