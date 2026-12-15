import { useState } from 'react'

import { AlertBanner, Badge, Button } from '../../shared/ui'
import './ReviewDecisionCard.css'


export type PendingPermissionRequest = {
    request_id: string
    tool_action: string
    resource_repo_id: string
    reason: string
}

export type ReviewDecisionFeedback = { status: 'saved' | 'error'; message: string }

type Decision = 'approved' | 'denied'


export function ReviewPermissionPanel({
    taskId,
    request,
    onProcessed,
}: {
    taskId: string
    request: PendingPermissionRequest
    onProcessed: (feedback: ReviewDecisionFeedback) => void
}) {
    const [decisionInProgress, setDecisionInProgress] = useState<Decision | null>(null)
    const [errorMessage, setErrorMessage] = useState('')

    async function submitDecision(decision: Decision) {
        if (decisionInProgress) return

        setDecisionInProgress(decision)
        setErrorMessage('')
        try {
            const taskPath = `/api/tasks/${encodeURIComponent(taskId)}`
            const response = await fetch(
                `${taskPath}/permission-requests/${encodeURIComponent(request.request_id)}`,
                {
                    method: 'PATCH',
                    headers: {
                        'Content-Type': 'application/json',
                        'X-Office-Action': 'task-permission-decision',
                    },
                    body: JSON.stringify({ decision }),
                },
            )

            if (response.status === 401) throw new Error('GitHub 계정을 다시 연결해 주세요.')
            if (response.status === 409) {
                onProcessed({ status: 'error', message: '이 권한 요청은 더 이상 결정할 수 없습니다.' })
                return
            }
            if (response.status !== 204) throw new Error('권한 결정을 저장하지 못했습니다.')

            onProcessed({
                status: 'saved',
                message: decision === 'approved' ? '권한 요청을 승인했습니다.' : '권한 요청을 거절했습니다.',
            })
        } catch (error) {
            setErrorMessage(error instanceof Error ? error.message : '권한 결정을 저장하지 못했습니다.')
        } finally {
            setDecisionInProgress(null)
        }
    }

    return (
        <section
            className="review-decision-card review-decision-card--pending"
            aria-labelledby="review-permission-title"
        >
            <header className="review-decision-header">
                <div className="review-decision-title-group">
                    <div className="review-decision-badges">
                        <Badge tone="warning" dot pulse>승인 필요</Badge>
                        <Badge tone="neutral">임시 권한</Badge>
                    </div>
                    <h3 id="review-permission-title" className="review-decision-title">
                        임시 권한 요청
                    </h3>
                    <p className="review-decision-subtitle">
                        에이전트가 현재 권한 모드의 기본 허용 범위를 벗어난 작업을 요청했습니다.
                    </p>
                </div>
                <span className="review-decision-id" title={request.request_id}>
                    #{request.request_id.slice(0, 8)}
                </span>
            </header>

            <dl className="decision-scope-grid">
                <div className="decision-field">
                    <dt>요청 도구 행동</dt>
                    <dd>
                        <code className="decision-code-value">{request.tool_action}</code>
                    </dd>
                </div>
                <div className="decision-field">
                    <dt>대상 저장소 ID</dt>
                    <dd>
                        <code className="decision-code-value">{request.resource_repo_id}</code>
                    </dd>
                </div>
                <div className="decision-field decision-field--full">
                    <dt>요청 사유</dt>
                    <dd>{request.reason}</dd>
                </div>
            </dl>

            <div className="decision-footer">
                <div className="decision-actions">
                    <Button
                        variant="success"
                        disabled={decisionInProgress !== null}
                        isLoading={decisionInProgress === 'approved'}
                        onClick={() => void submitDecision('approved')}
                    >
                        {decisionInProgress === 'approved' ? '승인 중…' : '권한 승인'}
                    </Button>
                    <Button
                        variant="danger"
                        disabled={decisionInProgress !== null}
                        isLoading={decisionInProgress === 'denied'}
                        onClick={() => void submitDecision('denied')}
                    >
                        {decisionInProgress === 'denied' ? '거절 중…' : '권한 거절'}
                    </Button>
                </div>
                <p className="decision-hint">
                    승인해도 이 작업과 연결된 단일 저장소 범위 내에서만 적용됩니다.
                </p>
            </div>

            {errorMessage && (
                <AlertBanner tone="danger" compact>{errorMessage}</AlertBanner>
            )}
        </section>
    )
}
