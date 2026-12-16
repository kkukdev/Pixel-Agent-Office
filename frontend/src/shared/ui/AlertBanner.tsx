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


/**
 * 정보·성공·경고·위험 상태 메시지를 좌측 강조선과 함께 표시하는 공통 알림 배너
 *
 * @param props 알림 톤·제목·본문·보조 액션 및 ARIA role 옵션
 * @returns 알림 배너 JSX 요소
 */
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
