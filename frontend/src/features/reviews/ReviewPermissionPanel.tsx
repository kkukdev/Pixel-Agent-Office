import { useState } from 'react'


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
        <section className="review-decision-panel" aria-labelledby="review-permission-title">
            <h3 id="review-permission-title">임시 권한 요청</h3>
            <dl>
                <dt>도구 행동</dt>
                <dd><code>{request.tool_action}</code></dd>
                <dt>저장소 ID</dt>
                <dd>{request.resource_repo_id}</dd>
                <dt>요청 사유</dt>
                <dd>{request.reason}</dd>
            </dl>
            <div className="review-decision-actions">
                <button type="button" disabled={decisionInProgress !== null} onClick={() => void submitDecision('approved')}>
                    {decisionInProgress === 'approved' ? '승인 중…' : '승인'}
                </button>
                <button type="button" disabled={decisionInProgress !== null} onClick={() => void submitDecision('denied')}>
                    {decisionInProgress === 'denied' ? '거절 중…' : '거절'}
                </button>
            </div>
            {errorMessage && <p role="alert">{errorMessage}</p>}
        </section>
    )
}
