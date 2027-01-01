import { AlertBanner, Button } from '../../shared/ui'
import { TaskPlanDetails } from './TaskPlanDetails'
import { TaskResultViewer } from './TaskResultViewer'
import { TaskRuntimeCard } from './TaskRuntimeCard'
import { TaskSnapshotQaCard } from './TaskSnapshotQaCard'
import { ReviewChangePanel } from '../reviews/ReviewChangePanel'
import { ReviewPermissionPanel } from '../reviews/ReviewPermissionPanel'
import { ReviewPublicationCard } from '../reviews/ReviewPublicationCard'
import { WorkspaceExplorer } from '../workspace'
import { resolveReviewPublicationVisibility } from './taskDetailValidation'
import { TaskDetailBreadcrumb, TaskDetailHeader } from './TaskDetailHeader'
import { TaskPriorityCard } from './TaskPriorityCard'
import { useTaskDetail } from './useTaskDetail'
import './TaskDetailView.css'


export interface TaskDetailViewProps {
    taskId: string
    eventRevision: number
    onSelectTask: (taskId: string) => void
}


/**
 * 일반 작업·PM 계획·정기 리서치·PR 리뷰 공통 상세 조회 및 헤더·우선순위·계획·결과·리뷰 동작 조합 컨테이너
 *
 * @param props 작업 ID, SSE 갱신 리비전 및 관련 작업 선택 콜백
 * @returns 작업 상세 본문 JSX 요소
 */
export function TaskDetailView({
    taskId,
    eventRevision,
    onSelectTask,
}: TaskDetailViewProps) {
    const {
        detail,
        refreshCount,
        isSavingPriority,
        setIsSavingPriority,
        priorityFeedback,
        setPriorityFeedback,
        decisionFeedback,
        refreshTask,
        refreshAfterDecision,
        updateReviewPublication,
    } = useTaskDetail(taskId, eventRevision)

    const task = detail.status === 'ready' ? detail.task : null
    const parentTaskId = task?.parent_task_id ?? null
    const { canManualPublish, showPublicationCard } = resolveReviewPublicationVisibility(task)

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

                    {task.runtime && <TaskRuntimeCard runtime={task.runtime} />}
                    {task.workspace_project_id && <WorkspaceExplorer projectId={task.workspace_project_id} taskId={task.task_id} />}
                    {task.snapshot_qa && (
                        <TaskSnapshotQaCard
                            key={`${taskId}-${task.snapshot_qa.review_task_id}-${task.snapshot_qa.status}`}
                            taskId={taskId}
                            qa={task.snapshot_qa}
                            onProcessed={refreshAfterDecision}
                        />
                    )}
                    {task.error_code && task.error_code !== task.runtime?.error_code
                        && task.error_code !== task.review_publication?.error_code && (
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
                            onPublished={updateReviewPublication}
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
