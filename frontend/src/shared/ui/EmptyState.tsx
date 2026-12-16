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


/**
 * 빈 목록 또는 로딩 대기 상태를 아이콘·스피너·안내 문구로 표시하는 공통 상태 박스
 *
 * @param props 제목·설명·아이콘·액션 버튼·로딩/컴팩트 표시 옵션
 * @returns 빈 상태 컨테이너 JSX 요소
 */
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
