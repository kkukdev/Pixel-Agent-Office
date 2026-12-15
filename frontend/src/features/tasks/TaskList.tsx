import { useState } from 'react'

import { useApiList } from '../../shared/api/useApiList'
import {
    AlertBanner,
    Badge,
    Button,
    EmptyState,
    getTaskStatusTone,
    Tabs,
    type TabOption,
} from '../../shared/ui'
import {
    formatTaskTimestamp,
    roleLabels,
    statusLabels,
    taskKindLabels,
} from './taskStatusLabels'
import type { TaskSummary } from './taskSummary'
import './TaskList.css'


const ACTIVE_STATUSES = new Set([
    'queued',
    'running',
    'planning',
    'waiting_children',
    'waiting_dependencies',
    'waiting_retry',
])

const AWAITING_STATUSES = new Set([
    'waiting_approval',
    'waiting_change_approval',
    'waiting_change_decision',
])

type TaskFilter = 'all' | 'active' | 'awaiting_decision' | 'completed' | 'failed'


function matchesFilter(task: TaskSummary, filter: TaskFilter): boolean {
    if (filter === 'all') return true
    if (filter === 'active') return ACTIVE_STATUSES.has(task.status)
    if (filter === 'awaiting_decision') return AWAITING_STATUSES.has(task.status)
    return task.status === filter
}


export function TaskList({
    eventRevision,
    onOpenTask,
}: {
    eventRevision: number
    onOpenTask: (taskId: string, trigger: HTMLButtonElement) => void
}) {
    const [filter, setFilter] = useState<TaskFilter>('all')
    const [refreshCount, setRefreshCount] = useState(0)

    const state = useApiList<TaskSummary>('/api/tasks?limit=20', refreshCount + eventRevision)
    const items = state.status === 'ready' ? state.items : []

    const awaitingTasks = items.filter((task) => AWAITING_STATUSES.has(task.status))
    const visibleTasks = items.filter((task) => matchesFilter(task, filter))

    const filterCounts: Record<TaskFilter, number> = {
        all: items.length,
        active: items.filter((task) => ACTIVE_STATUSES.has(task.status)).length,
        awaiting_decision: awaitingTasks.length,
        completed: items.filter((task) => task.status === 'completed').length,
        failed: items.filter((task) => task.status === 'failed').length,
    }

    const filterOptions: readonly TabOption<TaskFilter>[] = [
        { value: 'all', label: '전체', badge: filterCounts.all },
        { value: 'active', label: '진행 중', badge: filterCounts.active },
        {
            value: 'awaiting_decision',
            label: '승인 대기',
            badge: filterCounts.awaiting_decision,
            badgeTone: filterCounts.awaiting_decision > 0 ? 'warning' : 'default',
        },
        { value: 'completed', label: '완료', badge: filterCounts.completed },
        { value: 'failed', label: '실패', badge: filterCounts.failed },
    ]

    return (
        <div className="task-list-shell">
            {awaitingTasks.length > 0 && (
                <AlertBanner
                    tone="warning"
                    compact
                    title={`승인·결정이 필요한 작업 ${awaitingTasks.length}건`}
                    action={
                        <Button
                            variant="secondary"
                            size="sm"
                            onClick={(event) => onOpenTask(awaitingTasks[0].task_id, event.currentTarget)}
                        >
                            바로 확인
                        </Button>
                    }
                >
                    사용자 응답을 기다리는 작업은 실행 슬롯을 비운 채 대기 중입니다.
                </AlertBanner>
            )}

            <div className="task-list-header">
                <span className="task-list-count">최근 작업 최대 20건</span>
                <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => setRefreshCount((count) => count + 1)}
                >
                    새로고침
                </Button>
            </div>

            <Tabs
                variant="pills"
                ariaLabel="작업 상태 필터"
                options={filterOptions}
                value={filter}
                onChange={setFilter}
            />

            {state.status === 'loading' && (
                <EmptyState loading compact title="작업 목록을 불러오는 중입니다" />
            )}
            {state.status === 'error' && (
                <AlertBanner tone="danger" compact>{state.message}</AlertBanner>
            )}
            {state.status === 'ready' && visibleTasks.length === 0 && (
                <EmptyState
                    compact
                    icon="·"
                    title="해당 상태의 최근 작업이 없습니다"
                    description={
                        filter === 'all'
                            ? '좌석을 선택해 명령을 보내거나 GitHub PR 리뷰를 등록해 보세요.'
                            : '다른 상태 필터를 선택해 전체 작업 내역을 확인할 수 있습니다.'
                    }
                />
            )}

            {visibleTasks.length > 0 && (
                <ul className="task-list-cards">
                    {visibleTasks.map((task) => {
                        const isAwaiting = AWAITING_STATUSES.has(task.status)
                        const isRunning = task.status === 'running'
                        const statusText = statusLabels[task.status] ?? task.status
                        const roleName = task.role_id ? (roleLabels[task.role_id] ?? task.role_id) : null
                        const kindText = task.task_kind ? taskKindLabels[task.task_kind] : null
                        const title = task.summary || `작업 ${task.task_id.slice(0, 8)}`
                        const timestamp = formatTaskTimestamp(task.created_at)

                        return (
                            <li key={task.task_id}>
                                <button
                                    type="button"
                                    className={`task-card${isAwaiting ? ' task-card--attention' : ''}`}
                                    aria-haspopup="dialog"
                                    onClick={(event) => onOpenTask(task.task_id, event.currentTarget)}
                                >
                                    <div className="task-card-top">
                                        <div className="task-card-tags">
                                            {roleName ? (
                                                <Badge roleId={task.role_id ?? undefined} tone="brand">
                                                    {roleName}
                                                </Badge>
                                            ) : (
                                                <Badge tone="neutral">{kindText ?? '작업'}</Badge>
                                            )}
                                            {task.task_kind && task.task_kind !== 'command' && roleName && (
                                                <Badge tone="neutral">{kindText}</Badge>
                                            )}
                                        </div>
                                        <Badge
                                            tone={getTaskStatusTone(task.status)}
                                            dot
                                            pulse={isRunning || isAwaiting}
                                        >
                                            {statusText}
                                        </Badge>
                                    </div>

                                    <span className="task-card-title">{title}</span>

                                    <div className="task-card-meta">
                                        <span className="task-card-meta-left">
                                            <span>#{task.task_id.slice(0, 8)}</span>
                                            {task.permission_mode && (
                                                <span className="task-card-mode">모드 {task.permission_mode}</span>
                                            )}
                                        </span>
                                        {timestamp && <span>{timestamp}</span>}
                                    </div>
                                </button>
                            </li>
                        )
                    })}
                </ul>
            )}
        </div>
    )
}
