import { useEffect, useRef, useState } from 'react'

import { getErrorMessage } from '../../shared/api/apiClient'
import { classifyClientError, logClientEvent } from '../../shared/log/clientLog'
import type { PermissionMode } from './PermissionModeSelector'
import { resolveCommandRoutingMode, submitTaskCommand, type CommandRuntimeChoice } from './tasksApi'
import { useWebSearchDefaults, type WebSearchMode } from './webSearchMode'


/**
 * 역할 명령 입력, 권한·웹 검색 모드 선택, 중복 전송 방지 및 등록 피드백 관리 훅
 *
 * @param roleId 선택된 담당 역할 ID
 * @param onCommandRegistered 명령 접수 성공 시 생성된 작업 ID를 전달할 콜백
 * @param runtimeChoice 프로필 선택 데이터, 미완료 선택은 null로 전송 차단
 * @returns 폼 상태, 입력 변경 핸들러 및 명령 제출 함수
 */
export function useTaskCommandForm(
    roleId: string | null | undefined,
    onCommandRegistered: (taskId: string) => void,
    runtimeChoice?: CommandRuntimeChoice | null,
) {
    const [instruction, setInstruction] = useState('')
    const [permissionMode, setPermissionMode] = useState<PermissionMode>('B')
    const [webSearchOverride, setWebSearchOverride] = useState<{
        roleId: string | null | undefined
        mode: WebSearchMode
    } | null>(null)
    const [isSubmitting, setIsSubmitting] = useState(false)
    const [feedback, setFeedback] = useState<{ error: boolean; message: string } | null>(null)
    const pendingRequest = useRef<AbortController | null>(null)

    const searchDefaults = useWebSearchDefaults()
    const roleDefaultSearchMode = searchDefaults.defaultForRole(roleId)
    const webSearchMode = webSearchOverride && webSearchOverride.roleId === roleId
        ? webSearchOverride.mode
        : roleDefaultSearchMode

    useEffect(() => () => pendingRequest.current?.abort(), [])

    /** 명령 본문 갱신 및 이전 접수 피드백 초기화 */
    function changeInstruction(value: string) {
        setInstruction(value)
        setFeedback(null)
    }

    /** 현재 선택 역할에 대한 명시적 웹 검색 모드 지정 */
    function selectWebSearchMode(mode: WebSearchMode) {
        setWebSearchOverride({ roleId, mode })
    }

    /** 중복 제출을 차단하고 선택 역할·권한·검색 모드로 명령 접수 요청 실행 */
    async function submitCommand() {
        const message = instruction.trim()
        if (!message || !roleId || pendingRequest.current || runtimeChoice === null) return

        const controller = new AbortController()
        const routingMode = resolveCommandRoutingMode(roleId)
        pendingRequest.current = controller
        setIsSubmitting(true)
        setFeedback(null)
        try {
            // PM 자동 계획에서 사용자가 별도 지정하지 않았으면 생략해 각 하위 역할의 기본 검색 정책 유지
            const explicitPmMode = webSearchOverride && webSearchOverride.roleId === 'pm'
                ? webSearchOverride.mode
                : undefined
            const readsWorkspace = runtimeChoice?.runtime.capability === 'workspace_read'
            const requestedWebSearchMode = readsWorkspace ? 'off' : roleId === 'pm' ? explicitPmMode : webSearchMode

            const taskId = await submitTaskCommand(
                {
                    instruction: message,
                    roleId,
                    permissionMode: readsWorkspace ? 'B' : permissionMode,
                    webSearchMode: requestedWebSearchMode,
                    runtimeChoice,
                },
                controller.signal,
            )
            if (controller.signal.aborted) return

            setInstruction('')
            setFeedback({ error: false, message: '명령을 접수했습니다.' })
            logClientEvent('task_command_submitted', {
                area: 'tasks',
                action: routingMode,
                roleId,
                taskId,
                status: 'queued',
            })
            onCommandRegistered(taskId)
        } catch (error) {
            if (controller.signal.aborted) return
            logClientEvent(
                'task_command_failed',
                {
                    area: 'tasks',
                    action: routingMode,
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

    return {
        instruction,
        changeInstruction,
        permissionMode,
        setPermissionMode,
        webSearchMode,
        selectWebSearchMode,
        roleDefaultSearchMode,
        hasConfiguredSearchProvider: searchDefaults.hasConfiguredProvider,
        isSubmitting,
        feedback,
        submitCommand,
    }
}
