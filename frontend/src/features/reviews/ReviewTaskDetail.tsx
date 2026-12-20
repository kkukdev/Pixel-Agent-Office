import { useEffect, useState } from 'react'

import { getErrorMessage, requestJson } from '../../shared/api/apiClient'
import { AlertBanner, Button } from '../../shared/ui'
import { TaskPlanDetails } from '../tasks/TaskPlanDetails'
import { TaskResultViewer } from '../tasks/TaskResultViewer'
import { ReviewChangePanel } from './ReviewChangePanel'
import type { ReviewDecisionFeedback } from './ReviewDecisionCard'
import { ReviewPermissionPanel } from './ReviewPermissionPanel'
import { ReviewPublicationCard } from './ReviewPublicationCard'
import {
    isValidReviewTask,
    type ReviewPublicationInfo,
    type ReviewTask,
    type TaskFeedback,
} from './reviewTaskValidation'
import { TaskDetailBreadcrumb, TaskDetailHeader } from './TaskDetailHeader'
import { TaskPriorityCard } from './TaskPriorityCard'
import './ReviewTaskDetail.css'


type DetailState =
    | { status: 'loading' }
    | { status: 'ready'; task: ReviewTask }
    | { status: 'error'; message: string }


export interface ReviewTaskDetailProps {
    taskId: string
    eventRevision: number
    onSelectTask: (taskId: string) => void
}


/**
 * 작업 상세 데이터 조회 및 헤더·의사결정·우선순위·계획·게시·결과 뷰어 조합 컨테이너
 *
 * @param props 작업 ID, SSE 갱신 리비전 및 관련 작업 선택 콜백
 * @returns 작업 상세 본문 JSX 요소
 */
export function ReviewTaskDetail({
    taskId,
    eventRevision,
    onSelectTask,
}: ReviewTaskDetailProps) {
    const [detail, setDetail] = useState<DetailState>({ status: 'loading' })
    const [refreshCount, setRefreshCount] = useState(0)
    const [isSavingPriority, setIsSavingPriority] = useState(false)
    const [priorityFeedback, setPriorityFeedback] = useState<TaskFeedback | null>(null)
    const [decisionFeedback, setDecisionFeedback] = useState<ReviewDecisionFeedback | null>(null)

    const parentTaskId = detail.status === 'ready' ? detail.task.parent_task_id : null

    useEffect(() => {
        const controller = new AbortController()

        async function loadTask() {
            try {
                const payload = await requestJson<unknown>(`/api/tasks/${encodeURIComponent(taskId)}`, {
                    signal: controller.signal,
                    fallbackMessage: '작업 상태를 불러오지 못했습니다.',
                    statusMessages: {
                        401: 'GitHub 계정을 다시 연결해 주세요.',
                        404: '작업을 찾을 수 없습니다.',
                    },
                })
                if (!isValidReviewTask(payload, taskId)) {
                    throw new Error('작업 상세 응답 형식이 올바르지 않습니다.')
                }

                if (!controller.signal.aborted) {
                    setDetail({ status: 'ready', task: payload })
                }
            } catch (error) {
                if (!controller.signal.aborted) {
                    setDetail({
                        status: 'error',
                        message: getErrorMessage(error, '작업 상태를 불러오지 못했습니다.'),
                    })
                }
            }
        }

        void loadTask()
        return () => controller.abort()
    }, [taskId, refreshCount, eventRevision])

    function refreshTask() {
        setDetail({ status: 'loading' })
        setRefreshCount((count) => count + 1)
    }

    function refreshAfterDecision(feedback: ReviewDecisionFeedback) {
        setDecisionFeedback(feedback)
        refreshTask()
    }

    function handleReviewPublished(published: ReviewPublicationInfo) {
        setDetail((current) => current.status === 'ready'
            ? { ...current, task: { ...current.task, review_publication: published } }
            : current)
    }

    const task = detail.status === 'ready' ? detail.task : null
    const isCompletedReview = Boolean(
        task
        && task.status === 'completed'
        && task.result_markdown
        && (task.task_kind === 'review' || task.pull_number != null || task.review_publication !== null),
    )
    const canManualPublish = Boolean(isCompletedReview && !task?.review_publication?.github_url)
    const showPublicationCard = Boolean(task?.review_publication || isCompletedReview)

    return (
        <section aria-label="작업 상세" className="task-detail-body">
            {parentTaskId && (
                <TaskDetailBreadcrumb
                    taskId={taskId}
                    parentTaskId={parentTaskId}
                    onSelectTask={onSelectTask}
                />
            )}

            {detail.status === 'loading' && (
                <p className="task-detail-loading" role="status">작업 상태를 확인하는 중입니다.</p>
            )}

            {detail.status === 'error' && (
                <AlertBanner
                    tone="danger"
                    action={(
                        <Button variant="secondary" size="sm" onClick={refreshTask}>
                            다시 시도
                        </Button>
                    )}
                >
                    {detail.message}
                </AlertBanner>
            )}

            {priorityFeedback && (
                <AlertBanner
                    tone={priorityFeedback.status === 'error' ? 'danger' : 'success'}
                    compact
                >
                    {priorityFeedback.message}
                </AlertBanner>
            )}

            {decisionFeedback && (
                <AlertBanner
                    tone={decisionFeedback.status === 'error' ? 'danger' : 'success'}
                    compact
                >
                    {decisionFeedback.message}
                </AlertBanner>
            )}

            {task && (
                <>
                    <TaskDetailHeader
                        task={task}
                        isRefreshDisabled={isSavingPriority}
                        onRefresh={refreshTask}
                    />

                    {task.command && (
                        <div className="task-detail-instruction-box">
                            <p className="task-detail-section-label">전달된 명령</p>
                            <p className="task-instruction">{task.command.instruction}</p>
                        </div>
                    )}

                    {task.error_code && task.error_code !== task.review_publication?.error_code && (
                        <AlertBanner tone="danger" title="작업 실행 오류">
                            실패 코드: <code>{task.error_code}</code>
                        </AlertBanner>
                    )}

                    {task.status === 'waiting_approval' && (
                        task.pending_permission_request ? (
                            <ReviewPermissionPanel
                                key={task.pending_permission_request.request_id}
                                taskId={taskId}
                                request={task.pending_permission_request}
                                onProcessed={refreshAfterDecision}
                            />
                        ) : (
                            <AlertBanner tone="warning" compact>
                                현재 권한 요청을 확인할 수 없습니다.
                            </AlertBanner>
                        )
                    )}

                    {task.change_request && (
                        <ReviewChangePanel
                            key={task.change_request.request_id}
                            taskId={taskId}
                            taskStatus={task.status}
                            request={task.change_request}
                            onProcessed={refreshAfterDecision}
                        />
                    )}

                    {task.status === 'queued' && (
                        <TaskPriorityCard
                            key={`${task.task_id}-${task.priority}`}
                            taskId={taskId}
                            currentPriority={task.priority}
                            onSavingChange={setIsSavingPriority}
                            onFeedback={setPriorityFeedback}
                            onNeedRefresh={refreshTask}
                        />
                    )}

                    {task.command?.routing_mode === 'orchestrated' && (
                        <TaskPlanDetails
                            taskId={taskId}
                            refreshCount={refreshCount + eventRevision}
                            onSelectTask={onSelectTask}
                        />
                    )}

                    {showPublicationCard && (
                        <ReviewPublicationCard
                            key={`${task.task_id}-${refreshCount}`}
                            taskId={taskId}
                            publication={task.review_publication}
                            canManualPublish={canManualPublish}
                            onPublished={handleReviewPublished}
                            onNeedRefresh={refreshTask}
                        />
                    )}

                    {task.result_markdown && (
                        <TaskResultViewer
                            markdown={task.result_markdown}
                            searchTrace={task.search_trace}
                        />
                    )}
                </>
            )}
        </section>
    )
}
