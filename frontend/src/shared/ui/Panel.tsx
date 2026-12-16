import type { HTMLAttributes, ReactNode, Ref } from 'react'

import './Panel.css'


export type PanelVariant = 'default' | 'recessed' | 'accent'

export interface PanelProps extends Omit<HTMLAttributes<HTMLElement>, 'title'> {
    as?: 'section' | 'article' | 'div'
    variant?: PanelVariant
    title?: ReactNode
    titleId?: string
    titleRef?: Ref<HTMLHeadingElement>
    titleTabIndex?: number
    subtitle?: ReactNode
    actions?: ReactNode
    padded?: boolean
}


/**
 * 헤더(제목·부제·우측 액션)와 본문 영역을 갖춘 공통 픽셀 스튜디오 패널
 *
 * @param props 시맨틱 태그·패널 변형·헤더 구성·본문 패딩 여부 및 HTML 속성
 * @returns 패널 컨테이너 JSX 요소
 */
export function Panel({
    as: Component = 'section',
    variant = 'default',
    title,
    titleId,
    titleRef,
    titleTabIndex,
    subtitle,
    actions,
    padded = true,
    className,
    children,
    ...rest
}: PanelProps) {
    const classes = [
        'ui-panel',
        variant !== 'default' ? `ui-panel--${variant}` : '',
        className ?? '',
    ]
        .filter(Boolean)
        .join(' ')

    const hasHeader = Boolean(title || subtitle || actions)

    return (
        <Component
            className={classes}
            aria-labelledby={titleId ?? rest['aria-labelledby']}
            {...rest}
        >
            {hasHeader && (
                <header className="ui-panel-header">
                    <div className="ui-panel-heading">
                        {title && (
                            <h2
                                id={titleId}
                                ref={titleRef}
                                tabIndex={titleTabIndex}
                                className="ui-panel-title"
                            >
                                {title}
                            </h2>
                        )}
                        {subtitle && <p className="ui-panel-subtitle">{subtitle}</p>}
                    </div>
                    {actions && <div className="ui-panel-actions">{actions}</div>}
                </header>
            )}
            <div className={`ui-panel-body${padded ? '' : ' ui-panel-body--flush'}`}>
                {children}
            </div>
        </Component>
    )
}
