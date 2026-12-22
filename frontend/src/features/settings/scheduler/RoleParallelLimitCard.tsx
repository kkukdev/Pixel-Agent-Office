import { useId } from 'react'

import { AlertBanner, Badge, Button } from '../../../shared/ui'
import type { RoleSettings } from '../model/modelSettingsValidation'
import type { RunModelSettingsRequest } from '../model/useModelSettingsRequest'
import { useRoleParallelLimit } from './useRoleParallelLimit'


export interface RoleParallelLimitCardProps {
    role: RoleSettings
    disabled: boolean
    runRequest: RunModelSettingsRequest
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
    runRequest,
    onSaved,
}: RoleParallelLimitCardProps) {
    const labelId = useId()
    const hintId = useId()
    const { selectedLimit, selectLimit, pending, feedback, seatPresets, isDirty, canSave, saveRoleLimit } =
        useRoleParallelLimit(role, disabled, runRequest, onSaved)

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
                                    onClick={() => selectLimit(value)}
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
                        disabled={disabled || !canSave}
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
