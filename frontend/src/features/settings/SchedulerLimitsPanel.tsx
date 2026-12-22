import { useId, useRef, useState } from 'react'

import { getErrorMessage, requestVoid } from '../../shared/api/apiClient'
import { classifyClientError, logClientEvent } from '../../shared/log/clientLog'
import { AlertBanner, Badge, Button, Panel } from '../../shared/ui'
import {
    MODEL_SETTINGS_PATH,
    normalizedModelId,
    parseIntegerInput,
    validateModelLimitRows,
    type ModelLimitDraftRow,
    type ModelSettingsSnapshot,
} from './model/modelSettingsValidation'
import './SchedulerLimitsPanel.css'


export interface SchedulerLimitsPanelProps {
    settings: ModelSettingsSnapshot
    catalogs: Record<string, string[]>
    disabled: boolean
    onSaving: (saving: boolean) => void
    onSaved: (next: {
        maxConcurrentTasks: number
        providerModelLimits: Record<string, Record<string, number>>
    }) => void
}


/**
 * 오피스 전역 동시 실행 한도와 공급자·모델별 동시 실행 규칙 편집 패널
 *
 * @param props 현재 설정 스냅샷, 모델 후보 카탈로그 및 저장 상태 콜백
 * @returns 스케줄러 한도 설정 패널 JSX 요소
 */
export function SchedulerLimitsPanel({
    settings,
    catalogs,
    disabled,
    onSaving,
    onSaved,
}: SchedulerLimitsPanelProps) {
    const globalLimitInputId = useId()
    const globalLimitHintId = useId()
    const datalistPrefix = useId()
    const nextRowKey = useRef(0)

    const [maxConcurrentInput, setMaxConcurrentInput] = useState(
        () => String(settings.max_concurrent_tasks),
    )
    const [rows, setRows] = useState<ModelLimitDraftRow[]>(() => {
        const initial: ModelLimitDraftRow[] = []
        let index = 0
        for (const provider of settings.providers) {
            for (const [modelId, limit] of Object.entries(provider.model_max_parallel_runs)) {
                index += 1
                initial.push({
                    key: `initial-${index}`,
                    provider: provider.provider_id,
                    modelId,
                    limitInput: String(limit),
                })
            }
        }
        return initial
    })
    const [pending, setPending] = useState(false)
    const [feedback, setFeedback] = useState<{ error: boolean; text: string } | null>(null)

    const totalSeatCount = settings.roles.reduce((sum, role) => sum + role.seat_count, 0)
    const globalPresets = Array.from(
        new Set([1, 2, 4, 6, totalSeatCount].filter((value) => value >= 1)),
    ).sort((a, b) => a - b)

    const parsedGlobal = parseIntegerInput(maxConcurrentInput, 1)

    // 공급자별 카탈로그 후보와 현재 역할에 배정된 모델 ID를 병합해 자동완성 후보 구성
    const suggestedModelsByProvider: Record<string, string[]> = {}
    for (const provider of settings.providers) {
        const suggestions = new Set<string>(catalogs[provider.provider_id] ?? [])
        for (const role of settings.roles) {
            if (role.models.primary.provider === provider.provider_id && role.models.primary.model_id) {
                suggestions.add(normalizedModelId(role.models.primary))
            }
            if (role.models.fallback?.provider === provider.provider_id && role.models.fallback.model_id) {
                suggestions.add(normalizedModelId(role.models.fallback))
            }
        }
        suggestedModelsByProvider[provider.provider_id] = Array.from(suggestions)
    }

    const rowsWithErrors = validateModelLimitRows(rows)
    const canSave = parsedGlobal.valid
        && rowsWithErrors.every((entry) => entry.modelError === null && entry.limitError === null)

    function addModelLimitRow() {
        nextRowKey.current += 1
        const defaultProvider = settings.providers[0]?.provider_id ?? 'nvidia'
        setRows((current) => [
            ...current,
            {
                key: `row-${nextRowKey.current}`,
                provider: defaultProvider,
                modelId: '',
                limitInput: '1',
            },
        ])
        setFeedback(null)
    }

    function updateRow(key: string, patch: Partial<Omit<ModelLimitDraftRow, 'key'>>) {
        setRows((current) => current.map((row) => row.key === key ? { ...row, ...patch } : row))
        setFeedback(null)
    }

    function removeRow(key: string) {
        setRows((current) => current.filter((row) => row.key !== key))
        setFeedback(null)
    }

    async function saveScheduler() {
        if (!canSave || !parsedGlobal.valid || disabled || pending) return

        const providerModelLimits: Record<string, Record<string, number>> = {}
        const normalizedRows: ModelLimitDraftRow[] = []
        for (let index = 0; index < rows.length; index += 1) {
            const row = rows[index]
            const validation = rowsWithErrors[index]
            if (!validation.parsedLimit.valid) return
            if (!providerModelLimits[row.provider]) {
                providerModelLimits[row.provider] = {}
            }
            providerModelLimits[row.provider][validation.canonicalId] = validation.parsedLimit.value
            normalizedRows.push({
                ...row,
                modelId: validation.canonicalId,
                limitInput: String(validation.parsedLimit.value),
            })
        }

        setPending(true)
        onSaving(true)
        setFeedback(null)
        try {
            await requestVoid(`${MODEL_SETTINGS_PATH}/scheduler`, {
                method: 'PUT',
                action: 'scheduler-settings-update',
                jsonBody: {
                    max_concurrent_tasks: parsedGlobal.value,
                    provider_model_max_parallel_runs: providerModelLimits,
                },
                fallbackMessage: '동시 실행 한도를 저장하지 못했습니다.',
            })
            setMaxConcurrentInput(String(parsedGlobal.value))
            setRows(normalizedRows)
            logClientEvent('scheduler_limits_saved', {
                area: 'settings',
                status: parsedGlobal.value,
            })
            onSaved({
                maxConcurrentTasks: parsedGlobal.value,
                providerModelLimits,
            })
            setFeedback({
                error: false,
                text: '전역 및 모델별 동시 실행 한도를 저장했습니다. 새 작업 점유부터 바로 적용됩니다.',
            })
        } catch (error) {
            logClientEvent(
                'scheduler_limits_save_failed',
                {
                    area: 'settings',
                    errorCode: classifyClientError(error),
                },
                'warn',
            )
            setFeedback({
                error: true,
                text: getErrorMessage(error, '동시 실행 한도 저장 실패'),
            })
        } finally {
            setPending(false)
            onSaving(false)
        }
    }

    return (
        <Panel
            title="전역 · 모델별 동시 실행 한도"
            subtitle="오피스 전체에서 동시에 실행할 최대 작업 수와 특정 모델의 동시 실행 상한을 바로 수정·저장합니다."
            actions={(
                <Badge tone="brand" mono>
                    전역 {settings.max_concurrent_tasks}건 · 모델 규칙 {rows.length}건
                </Badge>
            )}
        >
            <form
                className="scheduler-limits-form"
                onSubmit={(event) => {
                    event.preventDefault()
                    void saveScheduler()
                }}
            >
                <fieldset className="role-model-fieldset" disabled={disabled || pending}>
                    <div className="scheduler-global-card">
                        <div className="settings-field">
                            <div className="settings-field-label-row">
                                <label htmlFor={globalLimitInputId}>오피스 전역 동시 실행 한도 (max_concurrent_tasks)</label>
                                <Badge tone="neutral" mono>
                                    전체 배정 좌석 {totalSeatCount}석
                                </Badge>
                            </div>

                            <div className="limit-inline-controls">
                                <div className="model-max-tokens-presets" role="group" aria-label="전역 동시 실행 한도 빠른 프리셋">
                                    {globalPresets.map((preset) => {
                                        const pressed = parsedGlobal.valid && parsedGlobal.value === preset
                                        return (
                                            <button
                                                key={preset}
                                                type="button"
                                                className="model-preset-chip"
                                                aria-pressed={pressed}
                                                onClick={() => {
                                                    setMaxConcurrentInput(String(preset))
                                                    setFeedback(null)
                                                }}
                                            >
                                                {preset}건{preset === totalSeatCount ? ' (전체)' : ''}
                                            </button>
                                        )
                                    })}
                                </div>

                                <div className="limit-number-input-group">
                                    <input
                                        id={globalLimitInputId}
                                        className="limit-number-input"
                                        type="number"
                                        min={1}
                                        step={1}
                                        value={maxConcurrentInput}
                                        aria-invalid={!parsedGlobal.valid || undefined}
                                        aria-describedby={globalLimitHintId}
                                        onChange={(event) => {
                                            setMaxConcurrentInput(event.target.value)
                                            setFeedback(null)
                                        }}
                                    />
                                    <span className="limit-number-unit">건</span>
                                </div>
                            </div>

                            {!parsedGlobal.valid ? (
                                <p id={globalLimitHintId} className="settings-field-error" role="alert">
                                    {parsedGlobal.message}
                                </p>
                            ) : (
                                <p id={globalLimitHintId} className="settings-field-hint">
                                    모든 워커가 공유하는 전체 동시 작업 상한입니다. 실제 동시 실행 수는 전역·역할·모델별 한도와 빈 좌석 수 중 가장 작은 값으로 제한됩니다.
                                </p>
                            )}
                        </div>
                    </div>

                    <div className="scheduler-model-limits-card">
                        <header className="scheduler-model-limits-header">
                            <div className="scheduler-model-limits-heading">
                                <h3 className="concurrency-summary-title">모델별 동시 실행 한도</h3>
                                <p className="settings-field-hint">
                                    목록에 없는 모델은 전역 한도를 따릅니다. 한도를 0으로 지정하면 해당 모델의 새 작업 점유를 일시 중지합니다.
                                </p>
                            </div>
                            <Button variant="secondary" size="sm" onClick={addModelLimitRow}>
                                + 모델 한도 추가
                            </Button>
                        </header>

                        {rows.length === 0 ? (
                            <p className="scheduler-model-empty">
                                지정된 모델별 한도가 없습니다. 필요한 경우 모델 한도를 추가해 특정 모델의 동시 호출 수를 제한할 수 있습니다.
                            </p>
                        ) : (
                            <div className="scheduler-model-rows">
                                {rows.map((row, index) => {
                                    const validation = rowsWithErrors[index]
                                    const listId = `${datalistPrefix}-${row.provider}`
                                    return (
                                        <div key={row.key} className="scheduler-model-row">
                                            <div className="settings-field">
                                                <label htmlFor={`${row.key}-provider`}>공급자</label>
                                                <select
                                                    id={`${row.key}-provider`}
                                                    value={row.provider}
                                                    onChange={(event) => updateRow(row.key, { provider: event.target.value })}
                                                >
                                                    {settings.providers.map((provider) => (
                                                        <option key={provider.provider_id} value={provider.provider_id}>
                                                            {provider.label}
                                                        </option>
                                                    ))}
                                                </select>
                                            </div>

                                            <div className="settings-field">
                                                <label htmlFor={`${row.key}-model`}>모델 ID</label>
                                                <input
                                                    id={`${row.key}-model`}
                                                    list={listId}
                                                    value={row.modelId}
                                                    maxLength={200}
                                                    placeholder="예: moonshotai/kimi-k3.1-pro"
                                                    aria-invalid={validation.modelError !== null || undefined}
                                                    onChange={(event) => updateRow(row.key, { modelId: event.target.value })}
                                                />
                                                {validation.modelError && (
                                                    <p className="settings-field-error" role="alert">{validation.modelError}</p>
                                                )}
                                            </div>

                                            <div className="settings-field scheduler-model-limit-field">
                                                <label htmlFor={`${row.key}-limit`}>최대 건수</label>
                                                <input
                                                    id={`${row.key}-limit`}
                                                    type="number"
                                                    min={0}
                                                    step={1}
                                                    value={row.limitInput}
                                                    aria-invalid={validation.limitError !== null || undefined}
                                                    onChange={(event) => updateRow(row.key, { limitInput: event.target.value })}
                                                />
                                                {validation.limitError && (
                                                    <p className="settings-field-error" role="alert">{validation.limitError}</p>
                                                )}
                                            </div>

                                            <div className="scheduler-model-row-remove">
                                                <Button
                                                    variant="ghost"
                                                    size="sm"
                                                    onClick={() => removeRow(row.key)}
                                                >
                                                    삭제
                                                </Button>
                                            </div>
                                        </div>
                                    )
                                })}
                            </div>
                        )}

                        {settings.providers.map((provider) => (
                            <datalist key={provider.provider_id} id={`${datalistPrefix}-${provider.provider_id}`}>
                                {(suggestedModelsByProvider[provider.provider_id] ?? []).map((id) => (
                                    <option key={id} value={id} />
                                ))}
                            </datalist>
                        ))}
                    </div>

                    <div className="role-model-save-bar">
                        <p className="role-model-save-note">
                            저장 시 config/scheduler.yaml에 반영되며 워커 재시작 없이 다음 폴링부터 적용됩니다.
                        </p>
                        <Button
                            type="submit"
                            variant="primary"
                            disabled={!canSave || disabled}
                            isLoading={pending}
                        >
                            {pending ? '저장 중…' : '동시 실행 한도 저장'}
                        </Button>
                    </div>
                </fieldset>

                {feedback && (
                    <AlertBanner tone={feedback.error ? 'danger' : 'success'} compact>
                        {feedback.text}
                    </AlertBanner>
                )}
            </form>
        </Panel>
    )
}
