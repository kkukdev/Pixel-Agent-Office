import { Assets, Rectangle, Sprite, Texture } from 'pixi.js'

import type { OfficeCharacterActivity, OfficeFacing } from './officeSeat'


const ACTIVITY_COLUMNS: Record<OfficeCharacterActivity, readonly [number, number]> = {
    idle: [1, 1],
    typing: [3, 4],
    reading: [5, 6],
}


export async function loadOfficeCharacterSheet(appearance: number) {
    const sheet = await Assets.load<Texture>(
        `${import.meta.env.BASE_URL}assets/characters/char_${appearance}.png`,
    )
    sheet.source.scaleMode = 'nearest'
    return sheet
}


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

        // 좌우 반전해도 스프라이트가 같은 위치에 그려지도록 앵커를 맞춘다.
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
