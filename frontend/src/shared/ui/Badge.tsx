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


/**
 * 상태 톤 또는 에이전트 역할 식별 색상을 표시하는 공통 픽셀 배지
 *
 * @param props 톤·역할 ID·상태 점·펄스 애니메이션·모노스페이스 표시 옵션
 * @returns 배지 span 요소
 */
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
