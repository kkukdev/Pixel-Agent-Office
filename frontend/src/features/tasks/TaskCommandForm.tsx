import { useEffect, useRef, useState } from 'react'

import type { OfficeSeatOption } from '../../engine/world/officeSeat'
import { getErrorMessage, requestJson } from '../../shared/api/apiClient'
import { classifyClientError, logClientEvent } from '../../shared/log/clientLog'
import { AlertBanner, Button } from '../../shared/ui'
import { PermissionModeSelector, type PermissionMode } from './PermissionModeSelector'
import { useWebSearchDefaults, type WebSearchMode } from './webSearchMode'
import { WebSearchModeSelector } from './WebSearchModeSelector'


/**
 * 선택된 좌석의 역할(PM 자동 계획 또는 직접 역할)과 권한 모드로 작업 명령을 등록하는 입력 폼
 *
 * @param props 선택된 좌석 정보 및 명령 등록 완료 콜백
 * @returns 작업 명령 입력 폼 JSX 요소
 */
export function TaskCommandForm({
    selectedSeat,
    onCommandRegistered,
}: {
    selectedSeat: OfficeSeatOption | undefined
    onCommandRegistered: (taskId: string) => void
}) {
    const [instruction, setInstruction] = useState('')
    const [permissionMode, setPermissionMode] = useState<PermissionMode>('B')
    const [webSearchOverride, setWebSearchOverride] = useState<{ roleId: string | null | undefined; mode: WebSearchMode } | null>(null)
    const [isSubmitting, setIsSubmitting] = useState(false)
    const [feedback, setFeedback] = useState<{ error: boolean; message: string } | null>(null)
    const pendingRequest = useRef<AbortController | null>(null)
    const roleId = selectedSeat?.roleId
    const searchDefaults = useWebSearchDefaults()
    const roleDefaultSearchMode = searchDefaults.defaultForRole(roleId)
    const webSearchMode = webSearchOverride && webSearchOverride.roleId === roleId
        ? webSearchOverride.mode
        : roleDefaultSearchMode

    useEffect(() => () => pendingRequest.current?.abort(), [])

    async function submitCommand() {
        const message = instruction.trim()
        if (!message || !roleId || pendingRequest.current) return

        const controller = new AbortController()
        pendingRequest.current = controller
        setIsSubmitting(true)
        setFeedback(null)
        try {
            // PM 자동 계획에서 사용자가 별도 지정하지 않았으면 생략해 각 하위 역할의 기본 검색 정책 유지
            const explicitPmMode = webSearchOverride && webSearchOverride.roleId === 'pm'
                ? webSearchOverride.mode
                : undefined
            const requestedWebSearchMode = roleId === 'pm' ? explicitPmMode : webSearchMode

            const payload = await requestJson<{ task_id?: unknown }>('/api/tasks/commands', {
                method: 'POST',
                action: 'task-command-create',
                jsonBody: {
                    instruction: message,
                    role_id: roleId,
                    // PM 역할은 하위 계획 생성(orchestrated), 그 외 역할은 단독 실행(direct)으로 라우팅
                    routing_mode: roleId === 'pm' ? 'orchestrated' : 'direct',
                    permission_mode: permissionMode,
                    ...(requestedWebSearchMode ? { web_search_mode: requestedWebSearchMode } : {}),
                },
                expectedStatus: 202,
                signal: controller.signal,
                fallbackMessage: '명령을 등록하지 못했습니다.',
                statusMessages: {
                    401: 'GitHub 계정을 다시 연결해 주세요.',
                },
            })
            if (typeof payload?.task_id !== 'string' || !payload.task_id) {
                throw new Error('접수된 작업 ID를 확인할 수 없습니다.')
            }
            if (controller.signal.aborted) return

            setInstruction('')
            setFeedback({ error: false, message: '명령을 접수했습니다.' })
            logClientEvent('task_command_submitted', {
                area: 'tasks',
                action: roleId === 'pm' ? 'orchestrated' : 'direct',
                roleId,
                taskId: payload.task_id,
                status: 'queued',
            })
            onCommandRegistered(payload.task_id)
        } catch (error) {
            if (controller.signal.aborted) return
            logClientEvent(
                'task_command_failed',
                {
                    area: 'tasks',
                    action: roleId === 'pm' ? 'orchestrated' : 'direct',
                    roleId,
                    errorCode: classifyClientError(error),
                },
                'warn',
            )
            setFeedback({
                error: true,
                message: getErrorMessage(error, '명령을 등록하지 못했습니다.'),
            })
        } finally {
            pendingRequest.current = null
            if (!controller.signal.aborted) setIsSubmitting(false)
        }
    }

    const placeholder = roleId === 'pm'
        ? 'PM에게 맡길 복합 목표를 입력해 주세요… (Ctrl+Enter로 전송)'
        : roleId
            ? `@${roleId}에게 지시할 작업을 입력해 주세요… (Ctrl+Enter로 전송)`
            : '먼저 오피스나 좌석 목록에서 담당 에이전트를 선택해 주세요.'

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
                    placeholder={placeholder}
                    required
                    disabled={isSubmitting}
                    onChange={(event) => {
                        setInstruction(event.target.value)
                        setFeedback(null)
                    }}
                    onKeyDown={(event) => {
                        if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
                            event.preventDefault()
                            void submitCommand()
                        }
                    }}
                />
            </div>

            <PermissionModeSelector
                value={permissionMode}
                onChange={setPermissionMode}
                disabled={isSubmitting}
            />

            <WebSearchModeSelector
                value={webSearchMode}
                onChange={(mode) => setWebSearchOverride({ roleId, mode })}
                roleDefault={roleId ? roleDefaultSearchMode : undefined}
                hasConfiguredProvider={searchDefaults.hasConfiguredProvider}
                disabled={!roleId || isSubmitting}
            />

            <Button
                type="submit"
                variant="primary"
                fullWidth
                isLoading={isSubmitting}
                disabled={!roleId || !instruction.trim()}
            >
                {isSubmitting ? '접수 중…' : '명령 보내기'}
            </Button>

            {selectedSeat && !roleId && (
                <AlertBanner tone="warning" compact>
                    선택한 좌석의 역할 설정을 확인해 주세요.
                </AlertBanner>
            )}
            {feedback && (
                <AlertBanner tone={feedback.error ? 'danger' : 'success'} compact>
                    {feedback.message}
                </AlertBanner>
            )}
        </form>
    )
}
