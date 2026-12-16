import type { ReactNode } from 'react'

import { AlertBanner } from '../../shared/ui'
import './ReviewDecisionCard.css'


export type ReviewDecisionFeedback = {
    status: 'saved' | 'error'
    message: string
}

export type DecisionCardState = 'pending' | 'approved' | 'denied'

export interface ReviewDecisionCardProps {
    state: DecisionCardState
    titleId: string
    title: string
    subtitle: string
    requestId: string
    badges: ReactNode
    errorMessage?: string
    children: ReactNode
}


/**
 * 임시 권한 요청과 요구사항 변경안 카드가 공유하는 의사결정 카드 컨테이너
 *
 * @param props 카드 상태 톤, 제목·부제, 요청 ID, 상태 배지, 오류 메시지 및 본문
 * @returns 의사결정 섹션 JSX 요소
 */
export function ReviewDecisionCard({
    state,
    titleId,
    title,
    subtitle,
    requestId,
    badges,
    errorMessage,
    children,
}: ReviewDecisionCardProps) {
    return (
        <section
            className={`review-decision-card review-decision-card--${state}`}
            aria-labelledby={titleId}
        >
            <header className="review-decision-header">
                <div className="review-decision-title-group">
                    <div className="review-decision-badges">{badges}</div>
                    <h3 id={titleId} className="review-decision-title">{title}</h3>
                    <p className="review-decision-subtitle">{subtitle}</p>
                </div>
                <span className="review-decision-id" title={requestId}>
                    #{requestId.slice(0, 8)}
                </span>
            </header>

            {children}

            {errorMessage && (
                <AlertBanner tone="danger" compact>{errorMessage}</AlertBanner>
            )}
        </section>
    )
}
