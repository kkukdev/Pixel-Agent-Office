import { useApiList } from '../../shared/api/useApiList'
import { AlertBanner, Badge, getTaskStatusTone } from '../../shared/ui'
import { roleLabels, statusLabels } from './taskStatusLabels'
import './TaskPlanDetails.css'


type PlannedTask = {
    task_id: string
    role_id: string
    instruction: string
    status: string
    depends_on: string[]
}

const activePulseStatuses = new Set([
    'running',
    'waiting_approval',
    'waiting_change_approval',
    'waiting_change_decision',
])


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

    if (state.status === 'loading') {
        return (
            <section aria-label="PM 하위 작업" className="task-plan">
                <h3 className="task-plan-title">PM 하위 작업 계획</h3>
                <p className="task-plan-status-text" role="status">하위 작업 타임라인을 불러오는 중입니다.</p>
            </section>
        )
    }

    if (state.status === 'error') {
        return (
            <section aria-label="PM 하위 작업" className="task-plan">
                <h3 className="task-plan-title">PM 하위 작업 계획</h3>
                <AlertBanner tone="danger" compact>{state.message}</AlertBanner>
            </section>
        )
    }

    if (state.items.length === 0) {
        return (
            <section aria-label="PM 하위 작업" className="task-plan">
                <h3 className="task-plan-title">PM 하위 작업 계획</h3>
                <p className="task-plan-status-text">아직 등록된 하위 작업이 없습니다.</p>
            </section>
        )
    }

    if (state.items.some((step) =>
        typeof step?.task_id !== 'string'
        || typeof step.role_id !== 'string'
        || typeof step.instruction !== 'string'
        || typeof step.status !== 'string'
        || !Array.isArray(step.depends_on)
        || step.depends_on.some((id) => typeof id !== 'string')
    )) {
        return (
            <section aria-label="PM 하위 작업" className="task-plan">
                <h3 className="task-plan-title">PM 하위 작업 계획</h3>
                <AlertBanner tone="danger" compact>하위 작업 응답 형식이 올바르지 않습니다.</AlertBanner>
            </section>
        )
    }

    const stepNumbers = new Map(state.items.map((step, index) => [step.task_id, index + 1]))
    const completedCount = state.items.filter((step) => step.status === 'completed').length
    const totalCount = state.items.length

    return (
        <section aria-label="PM 하위 작업" className="task-plan">
            <div className="task-plan-header">
                <h3 className="task-plan-title">PM 하위 작업 계획</h3>
                <div className="task-plan-progress">
                    <Badge tone={completedCount === totalCount ? 'success' : 'creative'} mono>
                        완료 {completedCount} / {totalCount}
                    </Badge>
                </div>
            </div>

            <ol className="task-plan-timeline">
                {state.items.map((step, index) => {
                    const stepNumber = index + 1
                    const tone = getTaskStatusTone(step.status)
                    const roleLabel = roleLabels[step.role_id] ?? step.role_id
                    const statusLabel = statusLabels[step.status] ?? step.status

                    return (
                        <li key={step.task_id} className="task-plan-step">
                            <div className="task-plan-rail" aria-hidden="true">
                                <span className={`task-plan-node task-plan-node--${tone}`}>
                                    {stepNumber}
                                </span>
                                <span className="task-plan-connector" />
                            </div>

                            <button
                                type="button"
                                className="task-plan-step-card"
                                onClick={() => onSelectTask(step.task_id)}
                            >
                                <div className="task-plan-step-top">
                                    <span className="task-plan-step-badges">
                                        <Badge roleId={step.role_id}>{roleLabel}</Badge>
                                        <Badge
                                            tone={tone}
                                            dot
                                            pulse={activePulseStatuses.has(step.status)}
                                        >
                                            {statusLabel}
                                        </Badge>
                                    </span>
                                    <span className="task-plan-step-link" aria-hidden="true">
                                        상세 보기 →
                                    </span>
                                </div>

                                <p className="task-plan-step-instruction">{step.instruction}</p>

                                <div className="task-plan-step-footer">
                                    <span className="task-plan-deps">
                                        {step.depends_on.length > 0 ? (
                                            <>
                                                <span>선행 단계</span>
                                                {step.depends_on.map((depId) => {
                                                    const depStep = stepNumbers.get(depId)
                                                    return (
                                                        <span key={depId} className="task-plan-dep-chip">
                                                            {depStep !== undefined ? `단계 ${depStep}` : `#${depId.slice(0, 8)}`}
                                                        </span>
                                                    )
                                                })}
                                            </>
                                        ) : (
                                            <span>독립 시작 가능</span>
                                        )}
                                    </span>
                                    <span className="task-plan-step-id">#{step.task_id.slice(0, 8)}</span>
                                </div>
                            </button>
                        </li>
                    )
                })}
            </ol>
        </section>
    )
}
