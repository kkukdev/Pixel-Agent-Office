import { useState } from 'react'

import { getErrorMessage, requestVoid } from '../../../shared/api/apiClient'
import { classifyClientError, logClientEvent } from '../../../shared/log/clientLog'
import { AlertBanner, Badge, Button } from '../../../shared/ui'
import {
    MODEL_SETTINGS_PATH,
    formatMaxTokensDraft,
    normalizedModelId,
    parseMaxTokensInput,
    resolveEffectiveModelLimit,
    type ModelConfig,
    type ModelSettingsSnapshot,
    type ParsedMaxTokens,
    type ProviderSettings,
    type RoleModelPair,
    type RoleSettings,
} from './modelSettingsValidation'
import { ModelSlotFields } from './ModelSlotFields'
import './RoleModelForm.css'


export interface RoleModelFormProps {
    role: RoleSettings
    settings: ModelSettingsSnapshot
    catalogs: Record<string, string[]>
    loadingCatalogs: ReadonlySet<string>
    onRefreshCatalog: (provider: ProviderSettings) => void
    onSaving: (saving: boolean) => void
    onSaved: (models: RoleModelPair) => void
}


/**
 * 선택된 역할의 주/예비 모델·max_tokens 편집, 응답 테스트, 실효 한도 요약 및 저장 폼
 *
 * @param props 대상 역할, 전체 설정 스냅샷, 공급자 카탈로그 및 저장·조회 콜백
 * @returns 역할 모델 편집 폼 JSX 요소
 */
export function RoleModelForm({
    role,
    settings,
    catalogs,
    loadingCatalogs,
    onRefreshCatalog,
    onSaving,
    onSaved,
}: RoleModelFormProps) {
    const [primary, setPrimary] = useState(role.models.primary)
    const [fallback, setFallback] = useState(role.models.fallback)
    const [primaryMaxTokensInput, setPrimaryMaxTokensInput] = useState(
        () => formatMaxTokensDraft(role.models.primary.max_tokens),
    )
    const [fallbackMaxTokensInput, setFallbackMaxTokensInput] = useState(
        () => formatMaxTokensDraft(role.models.fallback?.max_tokens),
    )
    const [saving, setSaving] = useState(false)
    const [testingSlot, setTestingSlot] = useState<'primary' | 'fallback' | null>(null)
    const [feedback, setFeedback] = useState<{ error: boolean; text: string } | null>(null)
    const [testFeedback, setTestFeedback] = useState<{
        slot: 'primary' | 'fallback'
        error: boolean
        text: string
    } | null>(null)

    const primaryId = normalizedModelId(primary)
    const fallbackId = fallback ? normalizedModelId(fallback) : ''
    const primaryMaxTokens = parseMaxTokensInput(primaryMaxTokensInput)
    const fallbackMaxTokens = fallback
        ? parseMaxTokensInput(fallbackMaxTokensInput)
        : ({ valid: true, value: null } as const)
    // 동일 공급자·모델 ID를 주/예비 모델에 중복 지정하는 구성 차단
    const duplicate = fallback !== null && primary.provider === fallback.provider && primaryId !== '' && primaryId === fallbackId
    const canSave = primaryId !== ''
        && primaryMaxTokens.valid
        && (fallback === null || (fallbackId !== '' && fallbackMaxTokens.valid))
        && !duplicate
    const isBusy = saving || testingSlot !== null

    async function test(slot: 'primary' | 'fallback', model: ModelConfig, parsedMaxTokens: ParsedMaxTokens) {
        const modelId = normalizedModelId(model)
        if (!modelId || !parsedMaxTokens.valid || isBusy) return
        setTestingSlot(slot)
        onSaving(true)
        setTestFeedback(null)
        const startedAt = performance.now()
        try {
            const payload = parsedMaxTokens.value !== null
                ? { model_id: modelId, max_tokens: parsedMaxTokens.value }
                : { model_id: modelId }
            await requestVoid(`${MODEL_SETTINGS_PATH}/${encodeURIComponent(model.provider)}/test`, {
                method: 'POST',
                action: `${model.provider}-model-test`,
                jsonBody: payload,
                fallbackMessage: '모델 ID를 확인해 주세요.',
            })
            logClientEvent('role_model_tested', {
                area: 'settings',
                action: slot,
                roleId: role.role_id,
                provider: model.provider,
                modelId,
                status: 'ok',
                elapsedMs: Math.round(performance.now() - startedAt),
            })
            const tokenNote = parsedMaxTokens.value !== null
                ? ` · max_tokens ${parsedMaxTokens.value.toLocaleString()}`
                : ''
            setTestFeedback({
                slot,
                error: false,
                text: `${slot === 'primary' ? '주 모델' : '예비 모델'} (${modelId}${tokenNote}) · 텍스트 응답 정상 확인`,
            })
        } catch (error) {
            logClientEvent(
                'role_model_test_failed',
                {
                    area: 'settings',
                    action: slot,
                    roleId: role.role_id,
                    provider: model.provider,
                    modelId,
                    elapsedMs: Math.round(performance.now() - startedAt),
                    errorCode: classifyClientError(error),
                },
                'warn',
            )
            setTestFeedback({
                slot,
                error: true,
                text: getErrorMessage(error, '모델 응답 확인 실패'),
            })
        } finally {
            setTestingSlot(null)
            onSaving(false)
        }
    }

    async function save() {
        if (!canSave || isBusy || !primaryMaxTokens.valid || !fallbackMaxTokens.valid) return
        setSaving(true)
        onSaving(true)
        setFeedback(null)
        const models: RoleModelPair = {
            primary: {
                provider: primary.provider,
                model_id: primaryId,
                max_tokens: primaryMaxTokens.value,
            },
            fallback: fallback && {
                provider: fallback.provider,
                model_id: fallbackId,
                max_tokens: fallbackMaxTokens.value,
            },
        }
        try {
            await requestVoid(`${MODEL_SETTINGS_PATH}/roles/${encodeURIComponent(role.role_id)}`, {
                method: 'PUT',
                action: 'role-models-update',
                jsonBody: models,
                fallbackMessage: '모델 ID를 확인해 주세요.',
            })
            setPrimary(models.primary)
            setFallback(models.fallback)
            setPrimaryMaxTokensInput(formatMaxTokensDraft(models.primary.max_tokens))
            setFallbackMaxTokensInput(formatMaxTokensDraft(models.fallback?.max_tokens))
            logClientEvent('role_models_saved', {
                area: 'settings',
                roleId: role.role_id,
                provider: models.primary.provider,
                modelId: models.primary.model_id,
                status: 'saved',
            })
            onSaved(models)
            setFeedback({ error: false, text: `${role.label} 모델 설정을 저장했습니다. 다음 작업부터 적용됩니다.` })
        } catch (error) {
            logClientEvent(
                'role_models_save_failed',
                {
                    area: 'settings',
                    roleId: role.role_id,
                    provider: models.primary.provider,
                    modelId: models.primary.model_id,
                    errorCode: classifyClientError(error),
                },
                'warn',
            )
            setFeedback({ error: true, text: getErrorMessage(error, '모델 설정 저장 실패') })
        } finally {
            setSaving(false)
            onSaving(false)
        }
    }

    const primaryLimit = primaryId ? resolveEffectiveModelLimit(settings, role.max_parallel_runs, primary) : null
    const fallbackLimit = fallback && fallbackId ? resolveEffectiveModelLimit(settings, role.max_parallel_runs, fallback) : null

    return (
        <form
            className="role-model-form"
            onSubmit={(event) => {
                event.preventDefault()
                void save()
            }}
        >
            <fieldset className="role-model-fieldset" disabled={isBusy}>
                <div className="model-pair-grid">
                    <ModelSlotFields
                        slot="primary"
                        label="주 모델"
                        model={primary}
                        maxTokensInput={primaryMaxTokensInput}
                        parsedMaxTokens={primaryMaxTokens}
                        providers={settings.providers}
                        catalogIds={catalogs[primary.provider] ?? []}
                        isLoadingCatalog={loadingCatalogs.has(primary.provider)}
                        onRefreshCatalog={onRefreshCatalog}
                        isTesting={testingSlot === 'primary'}
                        onChange={(nextModel, resetMaxTokens) => {
                            if (!nextModel) return
                            setPrimary(nextModel)
                            if (resetMaxTokens) setPrimaryMaxTokensInput('')
                        }}
                        onMaxTokensInputChange={setPrimaryMaxTokensInput}
                        onTest={(model) => test('primary', model, primaryMaxTokens)}
                    />
                    <ModelSlotFields
                        slot="fallback"
                        label="예비 모델"
                        model={fallback}
                        maxTokensInput={fallbackMaxTokensInput}
                        parsedMaxTokens={fallbackMaxTokens}
                        providers={settings.providers}
                        catalogIds={fallback ? (catalogs[fallback.provider] ?? []) : []}
                        isLoadingCatalog={fallback ? loadingCatalogs.has(fallback.provider) : false}
                        onRefreshCatalog={onRefreshCatalog}
                        optional
                        isTesting={testingSlot === 'fallback'}
                        onChange={(nextModel, resetMaxTokens) => {
                            setFallback(nextModel)
                            if (!nextModel || resetMaxTokens) setFallbackMaxTokensInput('')
                        }}
                        onMaxTokensInputChange={setFallbackMaxTokensInput}
                        onTest={(model) => test('fallback', model, fallbackMaxTokens)}
                    />
                </div>

                {testingSlot && (
                    <AlertBanner tone="info" compact>
                        {testingSlot === 'primary' ? '주 모델' : '예비 모델'}의 텍스트 응답을 확인하는 중입니다…
                    </AlertBanner>
                )}

                {testFeedback && (
                    <AlertBanner
                        tone={testFeedback.error ? 'danger' : 'success'}
                        title={testFeedback.slot === 'primary' ? '주 모델 테스트 결과' : '예비 모델 테스트 결과'}
                        compact
                    >
                        {testFeedback.text}
                    </AlertBanner>
                )}

                <section className="concurrency-summary-card" aria-label="동시 실행 한도 요약">
                    <div className="concurrency-summary-header">
                        <h3 className="concurrency-summary-title">{role.label} 적용 동시 실행 한도</h3>
                        <Badge roleId={role.role_id}>{role.label}</Badge>
                    </div>

                    <dl className="concurrency-metrics-grid">
                        <div className="concurrency-metric">
                            <dt>오피스 전역 한도</dt>
                            <dd>{settings.max_concurrent_tasks}건</dd>
                            <span className="concurrency-metric-sub">전체 동시 작업 상한</span>
                        </div>
                        <div className="concurrency-metric">
                            <dt>{role.label} 역할 한도</dt>
                            <dd>{role.max_parallel_runs}건</dd>
                            <span className="concurrency-metric-sub">해당 역할 동시 실행 상한</span>
                        </div>
                        <div className="concurrency-metric concurrency-metric--applied">
                            <dt>주 모델 실제 적용</dt>
                            <dd>{primaryLimit ? `${primaryLimit.effective}건` : '-'}</dd>
                            <span className="concurrency-metric-sub">
                                {primaryLimit?.modelSpecific !== null && primaryLimit?.modelSpecific !== undefined
                                    ? `모델별 상한 ${primaryLimit.modelSpecific}건 반영`
                                    : '전역 · 역할 기준 적용'}
                            </span>
                        </div>
                        <div className="concurrency-metric concurrency-metric--applied">
                            <dt>예비 모델 실제 적용</dt>
                            <dd>{fallbackLimit ? `${fallbackLimit.effective}건` : '미사용'}</dd>
                            <span className="concurrency-metric-sub">
                                {fallbackLimit
                                    ? (fallbackLimit.modelSpecific !== null
                                        ? `모델별 상한 ${fallbackLimit.modelSpecific}건 반영`
                                        : '전역 · 역할 기준 적용')
                                    : '주 모델 실패 시 자동 전환 안 함'}
                            </span>
                        </div>
                    </dl>

                    <p className="concurrency-footnote">
                        실제 동시 실행 수는 전역 · 역할 · 모델별 한도 중 가장 작은 값으로 제한됩니다. 계정별 분당 요청·토큰 한도는 해당 공급자 콘솔에서 확인해 주세요.
                    </p>
                </section>

                {duplicate && (
                    <AlertBanner tone="danger" compact>
                        주 모델과 예비 모델을 서로 다르게 설정해 주세요.
                    </AlertBanner>
                )}

                <div className="role-model-save-bar">
                    <p className="role-model-save-note">
                        변경 사항은 저장 후 새로 시작되는 작업부터 적용됩니다.
                    </p>
                    <Button
                        type="submit"
                        variant="primary"
                        disabled={!canSave || testingSlot !== null}
                        isLoading={saving}
                    >
                        {saving ? '저장 중…' : `${role.label} 모델 설정 저장`}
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
