import { useState } from 'react'

import { ApiError, getErrorMessage, requestVoid } from '../../shared/api/apiClient'
import { Button } from '../../shared/ui'
import type { TaskFeedback } from './reviewTaskValidation'


export interface TaskPriorityCardProps {
    taskId: string
    currentPriority: number
    onSavingChange: (saving: boolean) => void
    onFeedback: (feedback: TaskFeedback | null) => void
    onNeedRefresh: () => void
}


/**
 * 대기(`queued`) 상태 작업의 실행 우선순위 수정 폼 카드
 *
 * @param props 작업 ID, 현재 우선순위 및 저장·피드백·새로고침 콜백
 * @returns 우선순위 조정 카드 JSX 요소
 */
export function TaskPriorityCard({
    taskId,
    currentPriority,
    onSavingChange,
    onFeedback,
    onNeedRefresh,
}: TaskPriorityCardProps) {
    const [priorityInput, setPriorityInput] = useState(() => String(currentPriority))
    const [isSaving, setIsSaving] = useState(false)

    const priority = Number(priorityInput)
    const canSavePriority = priorityInput.trim() !== ''
        && Number.isSafeInteger(priority)
        && priority !== currentPriority

    async function savePriority() {
        if (!canSavePriority || isSaving) return

        setIsSaving(true)
        onSavingChange(true)
        onFeedback(null)
        try {
            await requestVoid(`/api/tasks/${encodeURIComponent(taskId)}/priority`, {
                method: 'PATCH',
                action: 'task-priority-update',
                jsonBody: { priority },
                expectedStatus: 204,
                fallbackMessage: '우선순위를 저장하지 못했습니다.',
                statusMessages: {
                    401: 'GitHub 계정을 다시 연결해 주세요.',
                    404: '작업을 찾을 수 없습니다.',
                    409: '대기 중인 작업만 우선순위를 변경할 수 있습니다.',
                },
            })

            onFeedback({ status: 'saved', message: '우선순위를 저장했습니다.' })
            onNeedRefresh()
        } catch (error) {
            if (error instanceof ApiError && (error.status === 404 || error.status === 409)) {
                onNeedRefresh()
            }
            onFeedback({
                status: 'error',
                message: getErrorMessage(error, '우선순위를 저장하지 못했습니다.'),
            })
        } finally {
            setIsSaving(false)
            onSavingChange(false)
        }
    }

    return (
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
                        setPriorityInput(event.target.value)
                        onFeedback(null)
                    }}
                    disabled={isSaving}
                    aria-describedby="task-priority-hint"
                />
                <Button
                    type="submit"
                    variant="primary"
                    size="sm"
                    disabled={!canSavePriority}
                    isLoading={isSaving}
                >
                    {isSaving ? '저장 중…' : '우선순위 저장'}
                </Button>
            </form>
            <p id="task-priority-hint" className="task-priority-hint">
                숫자가 높을수록 대기 중인 다른 작업보다 먼저 실행됩니다.
            </p>
        </div>
    )
}
