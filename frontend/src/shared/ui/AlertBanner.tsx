import type { ReactNode } from 'react'

import './AlertBanner.css'


export type AlertTone = 'info' | 'success' | 'warning' | 'danger'

export interface AlertBannerProps {
    tone?: AlertTone
    title?: ReactNode
    children: ReactNode
    action?: ReactNode
    compact?: boolean
    role?: 'status' | 'alert'
    className?: string
}


export function AlertBanner({
    tone = 'info',
    title,
    children,
    action,
    compact = false,
    role,
    className,
}: AlertBannerProps) {
    const resolvedRole = role ?? (tone === 'danger' || tone === 'warning' ? 'alert' : 'status')
    const classes = [
        'ui-alert',
        `ui-alert--${tone}`,
        compact ? 'ui-alert--compact' : '',
        className ?? '',
    ]
        .filter(Boolean)
        .join(' ')

    return (
        <div className={classes} role={resolvedRole}>
            <div className="ui-alert-content">
                {title && <p className="ui-alert-title">{title}</p>}
                <div className="ui-alert-body">{children}</div>
            </div>
            {action && <div className="ui-alert-action">{action}</div>}
        </div>
    )
}
