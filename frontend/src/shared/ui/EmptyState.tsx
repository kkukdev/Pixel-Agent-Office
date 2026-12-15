import type { ReactNode } from 'react'

import './EmptyState.css'


export interface EmptyStateProps {
    title: ReactNode
    description?: ReactNode
    icon?: ReactNode
    action?: ReactNode
    loading?: boolean
    compact?: boolean
    className?: string
}


export function EmptyState({
    title,
    description,
    icon,
    action,
    loading = false,
    compact = false,
    className,
}: EmptyStateProps) {
    const classes = [
        'ui-empty-state',
        compact ? 'ui-empty-state--compact' : '',
        className ?? '',
    ]
        .filter(Boolean)
        .join(' ')

    return (
        <div className={classes} role={loading ? 'status' : undefined}>
            {(loading || icon) && (
                <div className="ui-empty-state-icon" aria-hidden="true">
                    {loading ? <span className="ui-empty-state-spinner" /> : icon}
                </div>
            )}
            <p className="ui-empty-state-title">{title}</p>
            {description && <p className="ui-empty-state-description">{description}</p>}
            {action && <div className="ui-empty-state-action">{action}</div>}
        </div>
    )
}
