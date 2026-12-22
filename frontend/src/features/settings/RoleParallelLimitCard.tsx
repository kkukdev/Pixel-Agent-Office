import { useId, useState } from 'react'

import { getErrorMessage, requestVoid } from '../../shared/api/apiClient'
import { classifyClientError, logClientEvent } from '../../shared/log/clientLog'
import { AlertBanner, Badge, Button } from '../../shared/ui'
import { MODEL_SETTINGS_PATH, type RoleSettings } from './model/modelSettingsValidation'


export interface RoleParallelLimitCardProps {
    role: RoleSettings
    disabled: boolean
    onSaving: (saving: boolean) => void
    onSaved: (maxParallelRuns: number) => void
}


/**
 * 선택된 에이전트 역할의 동시 실행 한도(0~배정 좌석 수) 프리셋 선택 및 저장 카드
 *
 * @param props 대상 역할 설정, 비활성 여부 및 저장 상태 콜백
 * @returns 역할별 동시 실행 한도 폼 JSX 요소
 */
export function RoleParallelLimitCard({
    role,
    disabled,
    onSaving,
    onSaved,
}: RoleParallelLimitCardProps) {
    const labelId = useId()
    const hintId = useId()
    const [selectedLimit, setSelectedLimit] = useState(role.max_parallel_runs)
    const [pending, setPending] = useState(false)
    const [feedback, setFeedback] = useState<{ error: boolean; text: string } | null>(null)

    const seatPresets = Array.from({ length: role.seat_count + 1 }, (_, index) => index)
    const isDirty = selectedLimit !== role.max_parallel_runs

    async function saveRoleLimit() {
        if (disabled || pending) return
        setPending(true)
        onSaving(true)
        setFeedback(null)
        try {
            await requestVoid(
                `${MODEL_SETTINGS_PATH}/roles/${encodeURIComponent(role.role_id)}/parallel-limit`,
                {
                    method: 'PUT',
                    action: 'role-parallel-limit-update',
                    jsonBody: { max_parallel_runs: selectedLimit },
                    fallbackMessage: '역할 동시 실행 한도를 저장하지 못했습니다.',
                },
            )
            logClientEvent('role_parallel_limit_saved', {
                area: 'settings',
                roleId: role.role_id,
                status: selectedLimit,
            })
            onSaved(selectedLimit)
            setFeedback({
                error: false,
                text: `${role.label} 역할의 동시 실행 한도를 ${selectedLimit}건으로 저장했습니다.`,
            })
        } catch (error) {
            logClientEvent(
                'role_parallel_limit_save_failed',
                {
                    area: 'settings',
                    roleId: role.role_id,
                    errorCode: classifyClientError(error),
                },
                'warn',
            )
            setFeedback({
                error: true,
                text: getErrorMessage(error, '역할 동시 실행 한도 저장 실패'),
            })
        } finally {
            setPending(false)
            onSaving(false)
        }
    }

    return (
        <form
            className="role-parallel-limit-card"
            onSubmit={(event) => {
                event.preventDefault()
                void saveRoleLimit()
            }}
        >
            <fieldset className="role-parallel-limit-fieldset" disabled={disabled || pending}>
                <div className="concurrency-summary-header">
                    <div className="provider-card-title-group">
                        <h3 className="concurrency-summary-title">{role.label} 역할 동시 실행 한도</h3>
                        <Badge roleId={role.role_id}>{role.label}</Badge>
                    </div>
                    <Badge tone="neutral" mono>
                        현재 {role.max_parallel_runs} / {role.seat_count}석
                    </Badge>
                </div>

                <div className="settings-field">
                    <span id={labelId} className="settings-field-label">
                        동시 실행 한도 (0 ~ {role.seat_count})
                    </span>
                    <div
                        className="model-max-tokens-presets"
                        role="group"
                        aria-labelledby={labelId}
                        aria-describedby={hintId}
                    >
                        {seatPresets.map((value) => {
                            const pressed = selectedLimit === value
                            return (
                                <button
                                    key={value}
                                    type="button"
                                    className="model-preset-chip"
                                    aria-pressed={pressed}
                                    onClick={() => {
                                        setSelectedLimit(value)
                                        setFeedback(null)
                                    }}
                                >
                                    {value === 0 ? '0 (중지)' : `${value}건`}
                                </button>
                            )
                        })}
                    </div>
                </div>

                <div className="role-parallel-limit-footer">
                    <p id={hintId} className="settings-field-hint">
                        0으로 지정하면 새 작업 점유를 일시 중지합니다. 배정된 좌석 수({role.seat_count}석) 이하로 설정할 수 있습니다.
                    </p>

                    <Button
                        type="submit"
                        variant={isDirty ? 'primary' : 'secondary'}
                        size="sm"
                        disabled={disabled}
                        isLoading={pending}
                    >
                        {pending ? '저장 중…' : `${role.label} 한도 저장`}
                    </Button>
                </div>
            </fieldset>

            {feedback && (
                <AlertBanner tone={feedback.error ? 'danger' : 'success'} compact>
                    {feedback.text}
                </AlertBanner>
            )}
        </form>
    )
}
