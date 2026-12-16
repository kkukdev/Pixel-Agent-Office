import { Assets, Rectangle, Sprite, Texture } from 'pixi.js'

import type { OfficeCharacterActivity, OfficeFacing } from './officeSeat'


const ACTIVITY_COLUMNS: Record<OfficeCharacterActivity, readonly [number, number]> = {
    idle: [1, 1],
    typing: [3, 4],
    reading: [5, 6],
}


/**
 * 지정된 외형 번호(0~11)의 픽셀 캐릭터 스프라이트 시트 로드 및 `nearest` 필터 적용
 *
 * @param appearance 캐릭터 외형 인덱스(0..11)
 * @returns 로드된 캐릭터 스프라이트 시트 텍스처
 */
export async function loadOfficeCharacterSheet(appearance: number) {
    const sheet = await Assets.load<Texture>(
        `${import.meta.env.BASE_URL}assets/characters/char_${appearance}.png`,
    )
    sheet.source.scaleMode = 'nearest'
    return sheet
}


/**
 * 16×32px 셀 격자 캐릭터 스프라이트와 포즈·활동·외형 전환 제어 함수 생성
 * 행 0: 아래, 행 1: 위, 행 2: 오른쪽(왼쪽은 좌우 반전) / 열 0~2: 걷기·대기, 열 3~4: 타이핑, 열 5~6: 문서 읽기
 *
 * @param sheet 캐릭터 스프라이트 시트 텍스처
 * @param facing 초기 시선 방향
 * @returns 스프라이트와 `setPose`·`setActivity`·`setSheet` 제어 객체
 */
export function createOfficeCharacter(sheet: Texture, facing: OfficeFacing) {
    const frameY: Record<OfficeFacing, number> = {
        down: 0,
        up: 32,
        left: 64,
        right: 64,
    }

    // 첫째 행은 아래, 둘째 행은 위, 셋째 행은 오른쪽(좌측은 반전) 프레임
    // 열 0~2: 걷기/대기, 열 3~4: 타이핑, 열 5~6: 문서 읽기(안경+문서)
    const frame = new Texture({
        source: sheet.source,
        frame: new Rectangle(16, frameY[facing], 16, 32),
        dynamic: true,
    })
    const sprite = new Sprite(frame)

    function setPose(direction: OfficeFacing, column = 1) {
        const x = column * 16
        const y = frameY[direction]

        if (frame.frame.x !== x || frame.frame.y !== y) {
            frame.frame.x = x
            frame.frame.y = y
            frame.update()
        }

        // 좌우 반전 시 스프라이트 위치 유지를 위한 앵커 보정
        sprite.anchor.x = direction === 'left' ? 1 : 0
        sprite.scale.x = direction === 'left' ? -1 : 1
    }

    function setActivity(activity: OfficeCharacterActivity, frameIndex = 0) {
        const columns = ACTIVITY_COLUMNS[activity]
        setPose(facing, columns[frameIndex % columns.length])
    }

    setPose(facing)
    sprite.once('destroyed', () => frame.destroy())

    function setSheet(nextSheet: Texture) {
        if (frame.source === nextSheet.source) return

        frame.source = nextSheet.source
        frame.update()
    }

    return { sprite, setPose, setActivity, setSheet }
}
