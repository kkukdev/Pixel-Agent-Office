import type { HTMLAttributes } from 'react'

import type { BadgeTone } from './statusTone'
import './Badge.css'


const knownRoleIds = new Set(['pm', 'developer', 'researcher', 'planner', 'qa', 'editor'])

export interface BadgeProps extends HTMLAttributes<HTMLSpanElement> {
    tone?: BadgeTone
    roleId?: string
    dot?: boolean
    pulse?: boolean
    mono?: boolean
}


export function Badge({
    tone = 'neutral',
    roleId,
    dot = false,
    pulse = false,
    mono = false,
    className,
    children,
    ...rest
}: BadgeProps) {
    const roleClass = roleId && knownRoleIds.has(roleId)
        ? `ui-badge--role-${roleId}`
        : `ui-badge--${tone}`

    const classes = [
        'ui-badge',
        roleClass,
        mono ? 'ui-badge--mono' : '',
        className ?? '',
    ]
        .filter(Boolean)
        .join(' ')

    return (
        <span className={classes} {...rest}>
            {dot && (
                <span
                    className={`ui-badge-dot${pulse ? ' ui-badge-dot--pulse' : ''}`}
                    aria-hidden="true"
                />
            )}
            {children}
        </span>
    )
}
