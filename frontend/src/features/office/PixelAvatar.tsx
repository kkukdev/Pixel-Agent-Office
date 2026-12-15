import './PixelAvatar.css'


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
