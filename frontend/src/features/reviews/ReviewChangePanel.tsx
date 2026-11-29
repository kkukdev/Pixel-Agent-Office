import { useState } from 'react'

import type { ReviewDecisionFeedback } from './ReviewPermissionPanel'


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
    const [isSaving, setIsSaving] = useState(false)
    const [errorMessage, setErrorMessage] = useState('')

    const canDecide = taskStatus === 'waiting_change_approval' && request.status === 'pending'
    const canChooseFollowUp = taskStatus === 'waiting_change_decision'
        && request.status === 'denied' && request.follow_up === null
    const actions: ChangeAction[] = []
    if (canDecide) actions.push('approved', 'denied')
    if (canChooseFollowUp) actions.push('explore_alternatives', 'pm_replan', 'stop')

    async function submitAction(action: ChangeAction) {
        if (isSaving) return

        setIsSaving(true)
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
            setIsSaving(false)
        }
    }

    return (
        <section className="review-decision-panel" aria-labelledby="review-change-title">
            <h3 id="review-change-title">요구사항 변경안</h3>
            <dl>
                <dt>원래 요구사항</dt>
                <dd>{request.original_requirement}</dd>
                <dt>제안 변경</dt>
                <dd>{request.proposed_change}</dd>
                <dt>변경 사유</dt>
                <dd>{request.reason}</dd>
                <dt>예상 영향</dt>
                <dd>{request.impact}</dd>
                <dt>대안</dt>
                <dd>{request.alternatives ?? '제시된 대안이 없습니다.'}</dd>
                {request.status !== 'pending' && (
                    <>
                        <dt>검토 결과</dt>
                        <dd>{actionLabels[request.status]}</dd>
                    </>
                )}
                {request.follow_up && (
                    <>
                        <dt>선택한 방향</dt>
                        <dd>{actionLabels[request.follow_up]}</dd>
                    </>
                )}
            </dl>
            {actions.length > 0 && (
                <div className="review-decision-actions">
                    {actions.map((action) => (
                        <button key={action} type="button" disabled={isSaving} onClick={() => void submitAction(action)}>
                            {actionLabels[action]}
                        </button>
                    ))}
                </div>
            )}
            {isSaving && <p role="status">결정을 저장하는 중입니다.</p>}
            {errorMessage && <p role="alert">{errorMessage}</p>}
        </section>
    )
}
