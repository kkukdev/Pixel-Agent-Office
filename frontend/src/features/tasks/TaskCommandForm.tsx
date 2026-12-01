import { useEffect, useRef, useState } from 'react'

import type { OfficeSeatOption } from '../../engine/world/officeSeat'


type PermissionMode = 'A' | 'B' | 'C'


export function TaskCommandForm({
    selectedSeat,
    onCommandRegistered,
}: {
    selectedSeat: OfficeSeatOption | undefined
    onCommandRegistered: (taskId: string) => void
}) {
    const [instruction, setInstruction] = useState('')
    const [permissionMode, setPermissionMode] = useState<PermissionMode>('B')
    const [isSubmitting, setIsSubmitting] = useState(false)
    const [feedback, setFeedback] = useState<{ error: boolean; message: string } | null>(null)
    const pendingRequest = useRef<AbortController | null>(null)
    const roleId = selectedSeat?.roleId

    useEffect(() => () => pendingRequest.current?.abort(), [])

    async function submitCommand() {
        const message = instruction.trim()
        if (!message || !roleId || pendingRequest.current) return

        const controller = new AbortController()
        pendingRequest.current = controller
        setIsSubmitting(true)
        setFeedback(null)
        try {
            const response = await fetch('/api/tasks/commands', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-Office-Action': 'task-command-create',
                },
                body: JSON.stringify({
                    instruction: message,
                    role_id: roleId,
                    routing_mode: roleId === 'pm' ? 'orchestrated' : 'direct',
                    permission_mode: permissionMode,
                }),
                signal: controller.signal,
            })
            if (response.status === 401) throw new Error('GitHub 계정을 다시 연결해 주세요.')

            const payload = await response.json().catch(() => null)
            if (response.status !== 202) {
                throw new Error(typeof payload?.detail === 'string'
                    ? payload.detail
                    : '명령을 등록하지 못했습니다.')
            }
            if (typeof payload?.task_id !== 'string' || !payload.task_id) {
                throw new Error('접수된 작업 ID를 확인할 수 없습니다.')
            }
            if (controller.signal.aborted) return

            setInstruction('')
            setFeedback({ error: false, message: '명령을 접수했습니다.' })
            onCommandRegistered(payload.task_id)
        } catch (error) {
            if (controller.signal.aborted) return
            setFeedback({
                error: true,
                message: error instanceof Error ? error.message : '명령을 등록하지 못했습니다.',
            })
        } finally {
            pendingRequest.current = null
            if (!controller.signal.aborted) setIsSubmitting(false)
        }
    }

    return (
        <form
            className="task-command-form"
            onSubmit={(event) => {
                event.preventDefault()
                void submitCommand()
            }}
        >
            <div>
                <label htmlFor="task-instruction">명령</label>
                <textarea
                    id="task-instruction"
                    rows={4}
                    value={instruction}
                    required
                    disabled={isSubmitting}
                    onChange={(event) => {
                        setInstruction(event.target.value)
                        setFeedback(null)
                    }}
                />
            </div>
            <div>
                <label htmlFor="command-permission-mode">권한 모드</label>
                <select
                    id="command-permission-mode"
                    value={permissionMode}
                    disabled={isSubmitting}
                    onChange={(event) => setPermissionMode(event.target.value as PermissionMode)}
                >
                    <option value="A">A · 승인형</option>
                    <option value="B">B · 반자율형</option>
                    <option value="C">C · 자율형</option>
                </select>
            </div>
            <button type="submit" disabled={!roleId || isSubmitting || !instruction.trim()}>
                {isSubmitting ? '접수 중…' : '명령 보내기'}
            </button>
            {selectedSeat && !roleId && <p role="status">선택한 좌석의 역할 설정을 확인해 주세요.</p>}
            {feedback && <p role={feedback.error ? 'alert' : 'status'}>{feedback.message}</p>}
        </form>
    )
}
