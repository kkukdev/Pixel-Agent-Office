import { useState } from 'react'

import { AlertBanner, Badge, Button } from '../../shared/ui'
import type { ReviewDecisionFeedback } from './ReviewPermissionPanel'
import './ReviewDecisionCard.css'


type ChangeDecision = 'approved' | 'denied'
type ChangeFollowUp = 'explore_alternatives' | 'pm_replan' | 'stop'
type ChangeAction = ChangeDecision | ChangeFollowUp

export type RequirementChangeRequest = {
    request_id: string
    original_requirement: string
    proposed_change: string
    reason: string
    impact: string
    alternatives: string | null
    status: 'pending' | 'approved' | 'denied'
    follow_up: ChangeFollowUp | null
}

const actionLabels: Record<ChangeAction, string> = {
    approved: '승인',
    denied: '거절',
    explore_alternatives: '다른 방법 탐색',
    pm_replan: 'PM 재계획',
    stop: '작업 중단',
}

const followUpOptions: {
    action: ChangeFollowUp
    label: string
    description: string
    variant: 'primary' | 'secondary' | 'danger'
}[] = [
    {
        action: 'explore_alternatives',
        label: '다른 방법 탐색',
        description: '원래 요구사항을 유지한 채 담당 에이전트가 대안을 다시 찾습니다.',
        variant: 'primary',
    },
    {
        action: 'pm_replan',
        label: 'PM 재계획',
        description: 'PM이 전체 목표와 하위 단계 구성을 다시 세웁니다.',
        variant: 'secondary',
    },
    {
        action: 'stop',
        label: '작업 중단',
        description: '추가 진행 없이 현재 작업을 중단하고 기록을 남깁니다.',
        variant: 'danger',
    },
]


export function ReviewChangePanel({
    taskId,
    taskStatus,
    request,
    onProcessed,
}: {
    taskId: string
    taskStatus: string
    request: RequirementChangeRequest
    onProcessed: (feedback: ReviewDecisionFeedback) => void
}) {
    const [actionInProgress, setActionInProgress] = useState<ChangeAction | null>(null)
    const [errorMessage, setErrorMessage] = useState('')

    const canDecide = taskStatus === 'waiting_change_approval' && request.status === 'pending'
    const canChooseFollowUp = taskStatus === 'waiting_change_decision'
        && request.status === 'denied' && request.follow_up === null
    const needsAction = canDecide || canChooseFollowUp

    const cardStateClass = needsAction
        ? 'review-decision-card--pending'
        : request.status === 'approved'
            ? 'review-decision-card--approved'
            : 'review-decision-card--denied'

    async function submitAction(action: ChangeAction) {
        if (actionInProgress !== null) return

        setActionInProgress(action)
        setErrorMessage('')
        try {
            const isDecision = action === 'approved' || action === 'denied'
            const path = `/api/tasks/${encodeURIComponent(taskId)}/change-requests/${encodeURIComponent(request.request_id)}`
            const response = await fetch(isDecision ? path : `${path}/follow-up`, {
                method: 'PATCH',
                headers: {
                    'Content-Type': 'application/json',
                    'X-Office-Action': isDecision ? 'task-change-decision' : 'task-change-follow-up',
                },
                body: JSON.stringify(isDecision ? { decision: action } : { follow_up: action }),
            })

            if (response.status === 401) throw new Error('GitHub 계정을 다시 연결해 주세요.')
            if (response.status === 409) {
                onProcessed({ status: 'error', message: '변경안의 상태가 바뀌었습니다. 최신 상태를 확인해 주세요.' })
                return
            }
            if (response.status !== 204) throw new Error('변경안에 대한 결정을 저장하지 못했습니다.')

            onProcessed({ status: 'saved', message: '변경안에 대한 결정을 저장했습니다.' })
        } catch (error) {
            setErrorMessage(error instanceof Error ? error.message : '변경안에 대한 결정을 저장하지 못했습니다.')
        } finally {
            setActionInProgress(null)
        }
    }

    return (
        <section
            className={`review-decision-card ${cardStateClass}`}
            aria-labelledby="review-change-title"
        >
            <header className="review-decision-header">
                <div className="review-decision-title-group">
                    <div className="review-decision-badges">
                        {canDecide && <Badge tone="warning" dot pulse>변경안 승인 대기</Badge>}
                        {canChooseFollowUp && <Badge tone="warning" dot pulse>후속 방향 선택</Badge>}
                        {!needsAction && request.status === 'approved' && (
                            <Badge tone="success" dot>변경안 승인됨</Badge>
                        )}
                        {!needsAction && request.status === 'denied' && (
                            <Badge tone="neutral" dot>변경안 거절됨</Badge>
                        )}
                        {!needsAction && request.status === 'pending' && (
                            <Badge tone="neutral">검토 대기</Badge>
                        )}
                        <Badge tone="brand">요구사항 변경</Badge>
                    </div>
                    <h3 id="review-change-title" className="review-decision-title">
                        요구사항 변경안
                    </h3>
                    <p className="review-decision-subtitle">
                        {canDecide
                            ? '원래 요구사항과 제안 변경을 비교한 뒤 승인 또는 거절을 선택해 주세요.'
                            : canChooseFollowUp
                                ? '변경안을 거절했습니다. 에이전트의 다음 진행 방향을 선택해 주세요.'
                                : '이 작업에서 제안된 요구사항 변경 내용과 결정 이력입니다.'}
                    </p>
                </div>
                <span className="review-decision-id" title={request.request_id}>
                    #{request.request_id.slice(0, 8)}
                </span>
            </header>

            <div className="decision-compare-grid">
                <article className="decision-compare-box" aria-label="원래 요구사항">
                    <div className="decision-compare-head">
                        <h4 className="decision-compare-label">원래 요구사항</h4>
                        <Badge tone="neutral">기존</Badge>
                    </div>
                    <p className="decision-compare-body">{request.original_requirement}</p>
                </article>

                <article
                    className="decision-compare-box decision-compare-box--proposed"
                    aria-label="제안 변경"
                >
                    <div className="decision-compare-head">
                        <h4 className="decision-compare-label">제안 변경</h4>
                        <Badge tone="warning">변경안</Badge>
                    </div>
                    <p className="decision-compare-body">{request.proposed_change}</p>
                </article>
            </div>

            <dl className="decision-scope-grid">
                <div className="decision-field">
                    <dt>변경 사유</dt>
                    <dd>{request.reason}</dd>
                </div>
                <div className="decision-field">
                    <dt>예상 영향</dt>
                    <dd>{request.impact}</dd>
                </div>
                <div className="decision-field decision-field--full">
                    <dt>검토된 대안</dt>
                    <dd>
                        {request.alternatives ?? (
                            <span className="decision-field-muted">제시된 대안이 없습니다.</span>
                        )}
                    </dd>
                </div>
            </dl>

            {request.status !== 'pending' && (
                <div className="decision-resolution-strip">
                    <span className="decision-resolution-item">
                        <span>검토 결과</span>
                        <Badge tone={request.status === 'approved' ? 'success' : 'danger'}>
                            {actionLabels[request.status]}
                        </Badge>
                    </span>
                    {request.follow_up && (
                        <span className="decision-resolution-item">
                            <span>선택한 방향</span>
                            <Badge tone="brand">{actionLabels[request.follow_up]}</Badge>
                        </span>
                    )}
                </div>
            )}

            {canDecide && (
                <div className="decision-footer">
                    <div className="decision-actions">
                        <Button
                            variant="success"
                            disabled={actionInProgress !== null}
                            isLoading={actionInProgress === 'approved'}
                            onClick={() => void submitAction('approved')}
                        >
                            {actionInProgress === 'approved' ? '승인 중…' : '변경안 승인'}
                        </Button>
                        <Button
                            variant="danger"
                            disabled={actionInProgress !== null}
                            isLoading={actionInProgress === 'denied'}
                            onClick={() => void submitAction('denied')}
                        >
                            {actionInProgress === 'denied' ? '거절 중…' : '변경안 거절'}
                        </Button>
                    </div>
                    <p className="decision-hint">
                        거절을 선택하면 이어서 대안 탐색, PM 재계획, 작업 중단 중 하나를 고를 수 있습니다.
                    </p>
                </div>
            )}

            {canChooseFollowUp && (
                <div className="decision-footer">
                    <p className="decision-footer-prompt">후속 진행 방향 선택</p>
                    <div className="decision-followup-grid">
                        {followUpOptions.map((option) => (
                            <div key={option.action} className="decision-followup-option">
                                <p className="decision-followup-desc">{option.description}</p>
                                <Button
                                    variant={option.variant}
                                    size="sm"
                                    fullWidth
                                    disabled={actionInProgress !== null}
                                    isLoading={actionInProgress === option.action}
                                    onClick={() => void submitAction(option.action)}
                                >
                                    {actionInProgress === option.action ? '저장 중…' : option.label}
                                </Button>
                            </div>
                        ))}
                    </div>
                </div>
            )}

            {errorMessage && (
                <AlertBanner tone="danger" compact>{errorMessage}</AlertBanner>
            )}
        </section>
    )
}
