import type { OfficeSeatOption } from '../../engine/world/officeSeat'
import { AlertBanner, Button } from '../../shared/ui'
import { PermissionModeSelector } from './PermissionModeSelector'
import { TaskRuntimeSelector } from './TaskRuntimeSelector'
import { useTaskCommandForm } from './useTaskCommandForm'
import { useTaskRuntimeChoice } from './useTaskRuntimeChoice'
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
    const roleId = selectedSeat?.roleId
    const runtime = useTaskRuntimeChoice(roleId ?? undefined)
    const readsWorkspace = runtime.profile?.capability === 'workspace_read'
    const {
        instruction,
        changeInstruction,
        permissionMode,
        setPermissionMode,
        webSearchMode,
        selectWebSearchMode,
        roleDefaultSearchMode,
        hasConfiguredSearchProvider,
        isSubmitting,
        feedback,
        submitCommand,
    } = useTaskCommandForm(roleId, onCommandRegistered, runtime.request)

    const placeholder = roleId === 'pm'
        ? 'PM에게 맡길 복합 목표를 입력해 주세요… (Ctrl+Enter로 전송)'
        : roleId
            ? `@${roleId}에게 지시할 작업을 입력해 주세요… (Ctrl+Enter로 전송)`
            : '먼저 오피스나 역할 목록에서 담당 역할을 선택해 주세요.'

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
                    onChange={(event) => changeInstruction(event.target.value)}
                    onKeyDown={(event) => {
                        if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
                            event.preventDefault()
                            void submitCommand()
                        }
                    }}
                />
            </div>

            <TaskRuntimeSelector selection={runtime} disabled={isSubmitting} />

            {!readsWorkspace && (
                <>
                    <PermissionModeSelector
                        value={permissionMode}
                        onChange={setPermissionMode}
                        disabled={isSubmitting}
                    />
                    <WebSearchModeSelector
                        value={webSearchMode}
                        onChange={selectWebSearchMode}
                        roleDefault={roleId ? roleDefaultSearchMode : undefined}
                        hasConfiguredProvider={hasConfiguredSearchProvider}
                        disabled={!roleId || isSubmitting}
                    />
                </>
            )}

            <Button
                type="submit"
                variant="primary"
                fullWidth
                isLoading={isSubmitting}
                disabled={!roleId || !instruction.trim() || runtime.request === null}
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
