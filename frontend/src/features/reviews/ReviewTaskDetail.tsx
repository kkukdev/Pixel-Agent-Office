import { useEffect, useState } from 'react'

import { AlertBanner, Badge, Button, ConfirmDialog, getTaskStatusTone } from '../../shared/ui'
import {
    formatTaskTimestamp,
    roleLabels,
    statusLabels,
    taskKindLabels,
} from '../tasks/taskStatusLabels'
import { TaskPlanDetails } from '../tasks/TaskPlanDetails'
import { TaskResultViewer } from '../tasks/TaskResultViewer'
import type { TaskKind } from '../tasks/taskSummary'
import { ReviewChangePanel } from './ReviewChangePanel'
import type { RequirementChangeRequest } from './ReviewChangePanel'
import { ReviewPermissionPanel } from './ReviewPermissionPanel'
import type { PendingPermissionRequest, ReviewDecisionFeedback } from './ReviewPermissionPanel'
import './ReviewTaskDetail.css'


type ReviewTask = {
    task_id: string
    parent_task_id: string | null
    status: string
    priority: number
    permission_mode: string
    task_kind?: TaskKind | null
    role_id?: string | null
    summary?: string | null
    pull_number?: number | null
    created_at?: string | null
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
type PublishFeedback = { status: 'saved' | 'error'; message: string }
type ReviewPublicationInfo = NonNullable<ReviewTask['review_publication']>

const validTaskKinds = new Set<string>(['review', 'command', 'research', 'task'])

const activePulseStatuses = new Set([
    'running',
    'waiting_approval',
    'waiting_change_approval',
    'waiting_change_decision',
])

const permissionModeMeta: Record<string, { label: string; tone: 'neutral' | 'brand' | 'warning' }> = {
    A: { label: '모드 A · 승인형', tone: 'neutral' },
    B: { label: '모드 B · 반자율형', tone: 'brand' },
    C: { label: '모드 C · 자율형', tone: 'warning' },
}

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


function resolveTaskHeading(task: ReviewTask): string {
    const summary = task.summary?.trim()
    if (summary) return summary
    if (task.pull_number != null) return `PR #${task.pull_number} 리뷰`
    if (task.command?.instruction) {
        const firstLine = task.command.instruction.split(/\r?\n/).find((line) => line.trim())?.trim()
        if (firstLine) {
            return firstLine.length > 90 ? `${firstLine.slice(0, 89)}…` : firstLine
        }
    }
    return `작업 #${task.task_id.slice(0, 8)}`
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
    const [confirmPublishOpen, setConfirmPublishOpen] = useState(false)
    const [isPublishingReview, setIsPublishingReview] = useState(false)
    const [publishFeedback, setPublishFeedback] = useState<PublishFeedback | null>(null)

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
                    || (task.task_kind != null && !validTaskKinds.has(task.task_kind))
                    || (task.role_id != null && typeof task.role_id !== 'string')
                    || (task.summary != null && typeof task.summary !== 'string')
                    || (task.pull_number != null && !Number.isSafeInteger(task.pull_number))
                    || (task.created_at != null && typeof task.created_at !== 'string')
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
        setConfirmPublishOpen(false)
        setDetail({ status: 'loading' })
        setRefreshCount((count) => count + 1)
    }

    function refreshAfterDecision(feedback: ReviewDecisionFeedback) {
        setDecisionFeedback(feedback)
        refreshTask()
    }

    async function publishReviewToGitHub() {
        if (isPublishingReview) return

        setIsPublishingReview(true)
        setPublishFeedback(null)
        try {
            const response = await fetch(`/api/tasks/${encodeURIComponent(taskId)}/review-publication`, {
                method: 'POST',
                headers: {
                    'X-Office-Action': 'task-review-publish',
                },
            })

            const payload = await response.json().catch(() => null)
            if (!response.ok) {
                if (response.status === 401) throw new Error('GitHub 계정을 다시 연결해 주세요.')
                const serverDetail = typeof payload?.detail === 'string'
                    ? payload.detail
                    : 'GitHub PR에 리뷰를 게시하지 못했습니다.'
                if (response.status === 409 || response.status === 502) {
                    refreshTask()
                }
                throw new Error(serverDetail)
            }

            const published = payload as ReviewPublicationInfo
            if (
                !['internal', 'github', 'both'].includes(published?.mode)
                || (published.github_url !== null && (
                    typeof published.github_url !== 'string'
                    || !published.github_url.startsWith('https://github.com/')
                ))
                || (published.error_code !== null && typeof published.error_code !== 'string')
            ) {
                throw new Error('리뷰 게시 응답 형식이 올바르지 않습니다.')
            }

            setConfirmPublishOpen(false)
            setDetail((current) => current.status === 'ready'
                ? { ...current, task: { ...current.task, review_publication: published } }
                : current)
            setPublishFeedback({ status: 'saved', message: 'GitHub PR에 리뷰 보고서를 게시했습니다.' })
        } catch (error) {
            setConfirmPublishOpen(false)
            setPublishFeedback({
                status: 'error',
                message: error instanceof Error ? error.message : 'GitHub PR에 리뷰를 게시하지 못했습니다.',
            })
        } finally {
            setIsPublishingReview(false)
        }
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

    const task = detail.status === 'ready' ? detail.task : null
    const effectiveRoleId = task?.command?.role_id ?? task?.role_id ?? null
    const roleLabel = effectiveRoleId ? (roleLabels[effectiveRoleId] ?? effectiveRoleId) : null
    const statusTone = task ? getTaskStatusTone(task.status) : 'neutral'
    const statusLabel = task ? (statusLabels[task.status] ?? task.status) : ''
    const permissionMeta = task ? permissionModeMeta[task.permission_mode] : null
    const createdTimeLabel = formatTaskTimestamp(task?.created_at)
    const taskKindLabel = task?.task_kind ? taskKindLabels[task.task_kind] : null
    const routingLabel = task?.command
        ? (task.command.routing_mode === 'orchestrated'
            ? 'PM 자동 계획'
            : `직접 명령 · ${roleLabels[task.command.role_id] ?? task.command.role_id}`)
        : null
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
                <nav aria-label="작업 계층 이동" className="task-detail-breadcrumb">
                    <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => onSelectTask(parentTaskId)}
                    >
                        ← 부모 작업 #{parentTaskId.slice(0, 8)}
                    </Button>
                    <span className="task-detail-breadcrumb-sep" aria-hidden="true">/</span>
                    <span className="task-detail-breadcrumb-current">
                        현재 하위 작업 #{taskId.slice(0, 8)}
                    </span>
                </nav>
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
                    <header className="task-detail-hero">
                        <div className="task-detail-hero-top">
                            <div className="task-detail-hero-badges">
                                {effectiveRoleId && roleLabel && (
                                    <Badge roleId={effectiveRoleId}>{roleLabel}</Badge>
                                )}
                                {taskKindLabel && task.task_kind !== 'command' && (
                                    <Badge tone="brand">{taskKindLabel}</Badge>
                                )}
                                {task.command?.routing_mode === 'orchestrated' && (
                                    <Badge tone="creative">PM 자동 계획</Badge>
                                )}
                                <Badge
                                    tone={statusTone}
                                    dot
                                    pulse={activePulseStatuses.has(task.status)}
                                    role="status"
                                >
                                    {statusLabel}
                                </Badge>
                            </div>
                            <Button
                                variant="secondary"
                                size="sm"
                                onClick={refreshTask}
                                disabled={isSavingPriority}
                            >
                                상태 새로고침
                            </Button>
                        </div>

                        <h3 className="task-detail-hero-title">{resolveTaskHeading(task)}</h3>

                        <dl className="task-detail-meta-grid">
                            <div className="task-detail-meta-item">
                                <dt>권한 모드</dt>
                                <dd>
                                    <Badge tone={permissionMeta?.tone ?? 'neutral'}>
                                        {permissionMeta?.label ?? `모드 ${task.permission_mode}`}
                                    </Badge>
                                </dd>
                            </div>
                            <div className="task-detail-meta-item">
                                <dt>우선순위</dt>
                                <dd className="task-detail-meta-mono">{task.priority}</dd>
                            </div>
                            {routingLabel && (
                                <div className="task-detail-meta-item">
                                    <dt>실행 방식</dt>
                                    <dd>{routingLabel}</dd>
                                </div>
                            )}
                            {createdTimeLabel && (
                                <div className="task-detail-meta-item">
                                    <dt>등록 시각</dt>
                                    <dd className="task-detail-meta-mono" title={task.created_at ?? undefined}>
                                        {createdTimeLabel}
                                    </dd>
                                </div>
                            )}
                            <div className="task-detail-meta-item">
                                <dt>작업 ID</dt>
                                <dd className="task-detail-meta-mono">{task.task_id}</dd>
                            </div>
                        </dl>
                    </header>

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
                        <div className="task-priority-card">
                            <form
                                className="task-priority-form"
                                onSubmit={(event) => {
                                    event.preventDefault()
                                    void savePriority()
                                }}
                            >
                                <label htmlFor="task-priority">대기열 우선순위</label>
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
                                <Button
                                    type="submit"
                                    variant="primary"
                                    size="sm"
                                    disabled={!canSavePriority}
                                    isLoading={isSavingPriority}
                                >
                                    {isSavingPriority ? '저장 중…' : '우선순위 저장'}
                                </Button>
                            </form>
                            <p id="task-priority-hint" className="task-priority-hint">
                                숫자가 높을수록 대기 중인 다른 작업보다 먼저 실행됩니다.
                            </p>
                        </div>
                    )}

                    {task.command?.routing_mode === 'orchestrated' && (
                        <TaskPlanDetails
                            taskId={taskId}
                            refreshCount={refreshCount + eventRevision}
                            onSelectTask={onSelectTask}
                        />
                    )}

                    {showPublicationCard && (
                        <section aria-label="리뷰 게시 결과" className="task-publication-card">
                            <div className="task-publication-header">
                                <div className="task-publication-badges">
                                    <p className="task-detail-section-label">리뷰 게시 위치</p>
                                    {task.review_publication && (
                                        <Badge tone="brand">
                                            {publicationModeLabels[task.review_publication.mode]}
                                        </Badge>
                                    )}
                                    {task.review_publication?.error_code ? (
                                        <Badge tone="warning" dot>게시 주의</Badge>
                                    ) : task.review_publication?.github_url ? (
                                        <Badge tone="success" dot>GitHub 게시됨</Badge>
                                    ) : (
                                        <Badge tone="neutral">내부 저장</Badge>
                                    )}
                                </div>

                                <div className="task-publication-actions">
                                    {canManualPublish && (
                                        <Button
                                            variant="primary"
                                            size="sm"
                                            disabled={isPublishingReview}
                                            isLoading={isPublishingReview}
                                            onClick={() => setConfirmPublishOpen(true)}
                                        >
                                            {isPublishingReview ? 'GitHub 게시 중…' : 'GitHub PR에 게시'}
                                        </Button>
                                    )}
                                    {task.review_publication?.github_url && (
                                        <a
                                            className="task-publication-link"
                                            href={task.review_publication.github_url}
                                            target="_blank"
                                            rel="noopener noreferrer"
                                        >
                                            GitHub에서 리뷰 열기 ↗
                                        </a>
                                    )}
                                </div>
                            </div>

                            {publishFeedback && (
                                <AlertBanner
                                    tone={publishFeedback.status === 'error' ? 'danger' : 'success'}
                                    compact
                                >
                                    {publishFeedback.message}
                                </AlertBanner>
                            )}

                            {task.review_publication?.error_code && (
                                <AlertBanner tone="warning" compact>
                                    {task.review_publication.mode === 'both' && '오피스 보고서를 저장했습니다. '}
                                    {publicationErrors[task.review_publication.error_code]
                                        ?? task.review_publication.error_code}
                                </AlertBanner>
                            )}
                        </section>
                    )}

                    {task.result_markdown && (
                        <TaskResultViewer markdown={task.result_markdown} />
                    )}

                    <ConfirmDialog
                        open={confirmPublishOpen}
                        title="GitHub PR에 리뷰 보고서 게시"
                        description="아래 오피스 내부 PR 리뷰 보고서를 해당 GitHub PR 댓글로 게시합니다. 공개 저장소인 경우 외부에서 열람할 수 있으므로 민감한 정보가 없는지 확인한 뒤 게시해 주세요. (@ 멘션과 이미지·HTML 태그는 자동으로 무력화됩니다.)"
                        confirmLabel="GitHub PR에 게시"
                        cancelLabel="취소"
                        confirmVariant="primary"
                        isPending={isPublishingReview}
                        onConfirm={() => { void publishReviewToGitHub() }}
                        onCancel={() => setConfirmPublishOpen(false)}
                    />
                </>
            )}
        </section>
    )
}
