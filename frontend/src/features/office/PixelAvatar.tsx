import './PixelAvatar.css'


/**
 * 캐릭터 스프라이트 시트(`char_<appearance>.png`)의 정면 상반신을 크롭해 표시하는 픽셀 아바타
 *
 * @param props 외형 번호(0~11), 크기 변형 및 접근성 라벨
 * @returns 픽셀 아바타 span 요소
 */
export function PixelAvatar({
    appearance,
    size = 'md',
    label,
}: {
    appearance: number
    size?: 'sm' | 'md'
    label?: string
}) {
    const safeAppearance = Number.isInteger(appearance) && appearance >= 0 ? appearance : 0
    const imageUrl = `${import.meta.env.BASE_URL}assets/characters/char_${safeAppearance}.png`

    return (
        <span
            className={`pixel-avatar${size === 'sm' ? ' pixel-avatar--sm' : ''}`}
            style={{ backgroundImage: `url("${imageUrl}")` }}
            role={label ? 'img' : undefined}
            aria-label={label}
            aria-hidden={label ? undefined : true}
        />
    )
}
