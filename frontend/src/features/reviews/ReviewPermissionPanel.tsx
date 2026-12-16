import { useState } from 'react'

import { ApiError, getErrorMessage, requestVoid } from '../../shared/api/apiClient'
import { classifyClientError, logClientEvent } from '../../shared/log/clientLog'
import { Badge, Button } from '../../shared/ui'
import { ReviewDecisionCard, type ReviewDecisionFeedback } from './ReviewDecisionCard'


export type { ReviewDecisionFeedback }

export type PendingPermissionRequest = {
    request_id: string
    tool_action: string
    resource_repo_id: string
    reason: string
}

type Decision = 'approved' | 'denied'


/**
 * 작업 실행 중 요청된 임시 도구 권한의 승인·거절 의사결정 패널
 *
 * @param props 작업 ID, 대기 권한 요청 정보 및 결정 완료 콜백
 * @returns 임시 권한 요청 카드 JSX 요소
 */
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
            await requestVoid(
                `${taskPath}/permission-requests/${encodeURIComponent(request.request_id)}`,
                {
                    method: 'PATCH',
                    action: 'task-permission-decision',
                    jsonBody: { decision },
                    expectedStatus: 204,
                    fallbackMessage: '권한 결정을 저장하지 못했습니다.',
                    statusMessages: {
                        401: 'GitHub 계정을 다시 연결해 주세요.',
                    },
                },
            )

            logClientEvent('permission_decision_saved', {
                area: 'reviews',
                action: 'task-permission-decision',
                taskId,
                status: decision,
            })
            onProcessed({
                status: 'saved',
                message: decision === 'approved' ? '권한 요청을 승인했습니다.' : '권한 요청을 거절했습니다.',
            })
        } catch (error) {
            logClientEvent(
                'permission_decision_failed',
                {
                    area: 'reviews',
                    action: 'task-permission-decision',
                    taskId,
                    status: error instanceof ApiError ? error.status : undefined,
                    errorCode: classifyClientError(error),
                },
                'warn',
            )
            if (error instanceof ApiError && error.status === 409) {
                onProcessed({ status: 'error', message: '이 권한 요청은 더 이상 결정할 수 없습니다.' })
                return
            }
            setErrorMessage(getErrorMessage(error, '권한 결정을 저장하지 못했습니다.'))
        } finally {
            setDecisionInProgress(null)
        }
    }

    return (
        <ReviewDecisionCard
            state="pending"
            titleId="review-permission-title"
            title="임시 권한 요청"
            subtitle="에이전트가 현재 권한 모드의 기본 허용 범위를 벗어난 작업을 요청했습니다."
            requestId={request.request_id}
            badges={(
                <>
                    <Badge tone="warning" dot pulse>승인 필요</Badge>
                    <Badge tone="neutral">임시 권한</Badge>
                </>
            )}
            errorMessage={errorMessage}
        >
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
        </ReviewDecisionCard>
    )
}
