import { useEffect, useState } from 'react'

import { statusLabels } from '../tasks/taskStatusLabels'
import { TaskPlanDetails } from '../tasks/TaskPlanDetails'
import { ReviewChangePanel } from './ReviewChangePanel'
import type { RequirementChangeRequest } from './ReviewChangePanel'
import { ReviewPermissionPanel } from './ReviewPermissionPanel'
import type { PendingPermissionRequest, ReviewDecisionFeedback } from './ReviewPermissionPanel'


type ReviewTask = {
    task_id: string
    parent_task_id: string | null
    status: string
    priority: number
    permission_mode: string
    command: {
        role_id: string
        routing_mode: 'direct' | 'orchestrated'
        instruction: string
    } | null
    pending_permission_request: PendingPermissionRequest | null
    change_request: RequirementChangeRequest | null
    review_publication: {
        mode: 'internal' | 'github' | 'both'
        github_url: string | null
        error_code: string | null
    } | null
    result_markdown: string | null
    error_code: string | null
}

type DetailState =
    | { status: 'loading' }
    | { status: 'ready'; task: ReviewTask }
    | { status: 'error'; message: string }

type PriorityFeedback = { status: 'saved' | 'error'; message: string }

const publicationModeLabels = {
    internal: '오피스 내부',
    github: 'GitHub PR',
    both: '오피스 내부 및 GitHub PR',
}

const publicationErrors: Record<string, string> = {
    github_publish_permission_denied: '작업 또는 GitHub App에 리뷰 게시 권한이 없습니다.',
    github_publish_visibility: '비공개 저장소로 확인할 수 없어 GitHub 게시를 중단했습니다.',
    github_publish_pr_changed: '리뷰 이후 PR이 닫혔거나 커밋이 변경되었습니다.',
    github_publish_unconfirmed: 'GitHub에서 게시 결과를 확인하지 못했습니다. PR에서 게시 여부를 확인해 주세요.',
    github_publish_failed: 'GitHub에 리뷰를 게시하지 못했습니다.',
}


export function ReviewTaskDetail({
    taskId,
    eventRevision,
    onSelectTask,
}: {
    taskId: string
    eventRevision: number
    onSelectTask: (taskId: string) => void
}) {
    const [detail, setDetail] = useState<DetailState>({ status: 'loading' })
    const [refreshCount, setRefreshCount] = useState(0)
    const [priorityDraft, setPriorityDraft] = useState<string | null>(null)
    const [isSavingPriority, setIsSavingPriority] = useState(false)
    const [priorityFeedback, setPriorityFeedback] = useState<PriorityFeedback | null>(null)
    const [decisionFeedback, setDecisionFeedback] = useState<ReviewDecisionFeedback | null>(null)

    const parentTaskId = detail.status === 'ready' ? detail.task.parent_task_id : null
    const priorityInput = priorityDraft ?? (detail.status === 'ready' ? String(detail.task.priority) : '')
    const priority = Number(priorityInput)
    const canSavePriority = detail.status === 'ready'
        && detail.task.status === 'queued'
        && priorityInput.trim() !== ''
        && Number.isSafeInteger(priority)
        && priority !== detail.task.priority

    useEffect(() => {
        const controller = new AbortController()

        async function loadTask() {
            try {
                const response = await fetch(`/api/tasks/${encodeURIComponent(taskId)}`, {
                    signal: controller.signal,
                    cache: 'no-store',
                })

                if (response.status === 401) {
                    throw new Error('GitHub 계정을 다시 연결해 주세요.')
                }
                if (response.status === 404) {
                    throw new Error('작업을 찾을 수 없습니다.')
                }
                if (!response.ok) {
                    throw new Error('작업 상태를 불러오지 못했습니다.')
                }

                const task: ReviewTask = await response.json()
                const pending = task?.pending_permission_request
                const change = task?.change_request
                const command = task?.command
                const publication = task?.review_publication
                if (
                    task?.task_id !== taskId
                    || (task.parent_task_id != null && typeof task.parent_task_id !== 'string')
                    || typeof task.status !== 'string'
                    || !Number.isSafeInteger(task.priority)
                    || !['A', 'B', 'C'].includes(task.permission_mode)
                    || (command != null && (
                        typeof command.role_id !== 'string'
                        || typeof command.instruction !== 'string'
                        || !['direct', 'orchestrated'].includes(command.routing_mode)
                    ))
                    || (pending != null && (
                        typeof pending.request_id !== 'string'
                        || typeof pending.tool_action !== 'string'
                        || typeof pending.resource_repo_id !== 'string'
                        || typeof pending.reason !== 'string'
                    ))
                    || (change != null && (
                        typeof change.request_id !== 'string'
                        || typeof change.original_requirement !== 'string'
                        || typeof change.proposed_change !== 'string'
                        || typeof change.reason !== 'string'
                        || typeof change.impact !== 'string'
                        || (change.alternatives !== null && typeof change.alternatives !== 'string')
                        || !['pending', 'approved', 'denied'].includes(change.status)
                        || (change.follow_up !== null
                            && !['explore_alternatives', 'pm_replan', 'stop'].includes(change.follow_up))
                    ))
                    || (publication != null && (
                        !['internal', 'github', 'both'].includes(publication.mode)
                        || (publication.github_url !== null && (
                            typeof publication.github_url !== 'string'
                            || !publication.github_url.startsWith('https://github.com/')
                        ))
                        || (publication.error_code !== null && typeof publication.error_code !== 'string')
                    ))
                    || (task.result_markdown !== null && typeof task.result_markdown !== 'string')
                    || (task.error_code !== null && typeof task.error_code !== 'string')
                ) {
                    throw new Error('작업 상세 응답 형식이 올바르지 않습니다.')
                }

                if (!controller.signal.aborted) {
                    setDetail({ status: 'ready', task })
                }
            } catch (error) {
                if (!controller.signal.aborted) {
                    setDetail({
                        status: 'error',
                        message: error instanceof Error
                            ? error.message
                            : '작업 상태를 불러오지 못했습니다.',
                    })
                }
            }
        }

        void loadTask()
        return () => controller.abort()
    }, [taskId, refreshCount, eventRevision])

    function refreshTask() {
        setPriorityDraft(null)
        setDetail({ status: 'loading' })
        setRefreshCount((count) => count + 1)
    }

    function refreshAfterDecision(feedback: ReviewDecisionFeedback) {
        setDecisionFeedback(feedback)
        refreshTask()
    }

    async function savePriority() {
        if (!canSavePriority || isSavingPriority) return

        setIsSavingPriority(true)
        setPriorityFeedback(null)
        try {
            const response = await fetch(`/api/tasks/${encodeURIComponent(taskId)}/priority`, {
                method: 'PATCH',
                headers: {
                    'Content-Type': 'application/json',
                    'X-Office-Action': 'task-priority-update',
                },
                body: JSON.stringify({ priority }),
            })

            if (response.status === 401) throw new Error('GitHub 계정을 다시 연결해 주세요.')
            if (response.status === 404) {
                refreshTask()
                throw new Error('작업을 찾을 수 없습니다.')
            }
            if (response.status === 409) {
                refreshTask()
                throw new Error('대기 중인 작업만 우선순위를 변경할 수 있습니다.')
            }
            if (response.status !== 204) throw new Error('우선순위를 저장하지 못했습니다.')

            setPriorityFeedback({ status: 'saved', message: '우선순위를 저장했습니다.' })
            refreshTask()
        } catch (error) {
            setPriorityFeedback({
                status: 'error',
                message: error instanceof Error ? error.message : '우선순위를 저장하지 못했습니다.',
            })
        } finally {
            setIsSavingPriority(false)
        }
    }

    return (
        <section aria-label="작업 상세">
            <p>작업 ID {taskId}</p>
            <button
                type="button"
                onClick={refreshTask}
                disabled={detail.status === 'loading' || isSavingPriority}
            >
                상태 새로고침
            </button>

            {detail.status === 'loading' && <p role="status">작업 상태를 확인하는 중입니다.</p>}
            {detail.status === 'error' && <p role="alert">{detail.message}</p>}
            {priorityFeedback && (
                <p role={priorityFeedback.status === 'error' ? 'alert' : 'status'}>{priorityFeedback.message}</p>
            )}
            {decisionFeedback && (
                <p role={decisionFeedback.status === 'error' ? 'alert' : 'status'}>{decisionFeedback.message}</p>
            )}
            {detail.status === 'ready' && (
                <>
                    <p role="status">상태 {statusLabels[detail.task.status] ?? detail.task.status}</p>
                    <p>권한 모드 {detail.task.permission_mode}</p>
                    {detail.task.command && (
                        <>
                            <p>{detail.task.command.routing_mode === 'orchestrated'
                                ? 'PM 자동 계획'
                                : `직접 명령 · ${detail.task.command.role_id}`}</p>
                            <p className="task-instruction">{detail.task.command.instruction}</p>
                        </>
                    )}
                    {parentTaskId && (
                        <button type="button" onClick={() => onSelectTask(parentTaskId)}>
                            부모 작업 보기
                        </button>
                    )}
                    {detail.task.command?.routing_mode === 'orchestrated' && (
                        <TaskPlanDetails
                            taskId={taskId}
                            refreshCount={refreshCount + eventRevision}
                            onSelectTask={onSelectTask}
                        />
                    )}
                    {detail.task.status === 'waiting_approval' && (
                        detail.task.pending_permission_request ? (
                            <ReviewPermissionPanel
                                key={detail.task.pending_permission_request.request_id}
                                taskId={taskId}
                                request={detail.task.pending_permission_request}
                                onProcessed={refreshAfterDecision}
                            />
                        ) : <p role="status">현재 권한 요청을 확인할 수 없습니다.</p>
                    )}
                    {detail.task.change_request && (
                        <ReviewChangePanel
                            key={detail.task.change_request.request_id}
                            taskId={taskId}
                            taskStatus={detail.task.status}
                            request={detail.task.change_request}
                            onProcessed={refreshAfterDecision}
                        />
                    )}
                    {detail.task.status === 'queued' && (
                        <form
                            className="task-priority-form"
                            onSubmit={(event) => {
                                event.preventDefault()
                                void savePriority()
                            }}
                        >
                            <label htmlFor="task-priority">우선순위</label>
                            <input
                                id="task-priority"
                                type="number"
                                min={Number.MIN_SAFE_INTEGER}
                                max={Number.MAX_SAFE_INTEGER}
                                step={1}
                                required
                                value={priorityInput}
                                onChange={(event) => {
                                    setPriorityDraft(event.target.value)
                                    setPriorityFeedback(null)
                                }}
                                disabled={isSavingPriority}
                                aria-describedby="task-priority-hint"
                            />
                            <button type="submit" disabled={!canSavePriority || isSavingPriority}>
                                {isSavingPriority ? '저장 중…' : '우선순위 저장'}
                            </button>
                            <p id="task-priority-hint">숫자가 높을수록 먼저 실행됩니다.</p>
                        </form>
                    )}
                    {detail.task.error_code && detail.task.error_code !== detail.task.review_publication?.error_code && (
                        <p>실패 코드 {detail.task.error_code}</p>
                    )}
                    {detail.task.review_publication && (
                        <div>
                            <p>리뷰 게시 위치 · {publicationModeLabels[detail.task.review_publication.mode]}</p>
                            {detail.task.review_publication.github_url && (
                                <a href={detail.task.review_publication.github_url} target="_blank" rel="noreferrer">
                                    GitHub에서 리뷰 열기
                                </a>
                            )}
                            {detail.task.review_publication.error_code && (
                                <p>
                                    {detail.task.review_publication.mode === 'both' && '오피스 보고서를 저장했습니다. '}
                                    {publicationErrors[detail.task.review_publication.error_code]
                                        ?? detail.task.review_publication.error_code}
                                </p>
                            )}
                        </div>
                    )}
                    {detail.task.result_markdown && (
                        <pre style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>
                            {detail.task.result_markdown}
                        </pre>
                    )}
                </>
            )}
        </section>
    )
}
