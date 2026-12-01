import { useApiList } from '../../shared/api/useApiList'
import { statusLabels } from './taskStatusLabels'


type PlannedTask = {
    task_id: string
    role_id: string
    instruction: string
    status: string
    depends_on: string[]
}


export function TaskPlanDetails({
    taskId,
    refreshCount,
    onSelectTask,
}: {
    taskId: string
    refreshCount: number
    onSelectTask: (taskId: string) => void
}) {
    const state = useApiList<PlannedTask>(`/api/tasks/${encodeURIComponent(taskId)}/plan`, refreshCount)

    if (state.status === 'loading') return <p role="status">하위 작업을 불러오는 중입니다.</p>
    if (state.status === 'error') return <p role="alert">{state.message}</p>
    if (state.items.length === 0) return <p>등록된 하위 작업이 없습니다.</p>

    if (state.items.some((step) =>
        typeof step?.task_id !== 'string'
        || typeof step.role_id !== 'string'
        || typeof step.instruction !== 'string'
        || typeof step.status !== 'string'
        || !Array.isArray(step.depends_on)
        || step.depends_on.some((id) => typeof id !== 'string')
    )) {
        return <p role="alert">하위 작업 응답 형식이 올바르지 않습니다.</p>
    }

    const stepNumbers = new Map(state.items.map((step, index) => [step.task_id, index + 1]))

    return (
        <section aria-label="PM 하위 작업" className="task-plan">
            <h3>하위 작업</h3>
            <ol>
                {state.items.map((step) => (
                    <li key={step.task_id}>
                        <button type="button" onClick={() => onSelectTask(step.task_id)}>
                            {step.role_id} · {statusLabels[step.status] ?? step.status}
                        </button>
                        <p className="task-instruction">{step.instruction}</p>
                        {step.depends_on.length > 0 && (
                            <p>선행 단계 {step.depends_on.map((id) => stepNumbers.get(id) ?? id.slice(0, 8)).join(', ')}</p>
                        )}
                    </li>
                ))}
            </ol>
        </section>
    )
}
