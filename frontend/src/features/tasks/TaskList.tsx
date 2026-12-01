import { useState } from 'react'

import { statusLabels } from './taskStatusLabels'
import { useApiList } from '../../shared/api/useApiList'
import { ReviewTaskDetail } from '../reviews/ReviewTaskDetail'


type TaskSummary = {
    task_id: string
    status: string
}


const filters = [
    ['all', '전체'],
    ['active', '진행 중'],
    ['awaiting_decision', '승인·선택 대기'],
    ['completed', '완료'],
    ['failed', '실패'],
] as const


type TaskFilter = (typeof filters)[number][0]


export function TaskList({
    initialTaskId,
    eventRevision,
}: {
    initialTaskId: string | null
    eventRevision: number
}) {
    const [filter, setFilter] = useState<TaskFilter>('all')
    const [selectedTaskId, setSelectedTaskId] = useState(initialTaskId)
    const [refreshCount, setRefreshCount] = useState(0)

    const state = useApiList<TaskSummary>('/api/tasks?limit=20', refreshCount + eventRevision)

    const visibleTasks = state.status === 'ready'
        ? state.items.filter((task) => {
            if (filter === 'all') return true
            if (filter === 'active') {
                return ['queued', 'running', 'planning', 'waiting_children', 'waiting_dependencies']
                    .includes(task.status)
            }
            if (filter === 'awaiting_decision') {
                return ['waiting_approval', 'waiting_change_approval', 'waiting_change_decision'].includes(task.status)
            }
            return task.status === filter
        })
        : []

    return (
        <>
            <p>최근 작업 20개</p>
            <div role="group" aria-label="작업 상태 필터">
                {filters.map(([value, label]) => (
                    <button
                        key={value}
                        type="button"
                        aria-pressed={filter === value}
                        onClick={() => {
                            setFilter(value)
                            setSelectedTaskId(null)
                        }}
                    >
                        {label}
                    </button>
                ))}
            </div>

            <button type="button" onClick={() => setRefreshCount((count) => count + 1)}>
                목록 새로고침
            </button>

            {state.status === 'loading' && <p role="status">작업 목록을 불러오는 중입니다.</p>}
            {state.status === 'error' && <p role="alert">{state.message}</p>}
            {state.status === 'ready' && visibleTasks.length === 0 && (
                <p role="status">해당 상태의 최근 작업이 없습니다.</p>
            )}

            {visibleTasks.length > 0 && (
                <ul>
                    {visibleTasks.map((task) => (
                        <li key={task.task_id}>
                            <button
                                type="button"
                                aria-pressed={selectedTaskId === task.task_id}
                                onClick={() => setSelectedTaskId(task.task_id)}
                            >
                                작업 {task.task_id.slice(0, 8)} · {statusLabels[task.status] ?? task.status}
                            </button>
                        </li>
                    ))}
                </ul>
            )}

            {selectedTaskId && (
                <ReviewTaskDetail
                    key={selectedTaskId}
                    taskId={selectedTaskId}
                    eventRevision={eventRevision}
                    onSelectTask={setSelectedTaskId}
                />
            )}
        </>
    )
}
