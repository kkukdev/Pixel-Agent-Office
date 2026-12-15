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
