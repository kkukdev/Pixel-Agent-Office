import { AlertBanner, Badge, Button } from '../../../shared/ui'
import { resolveEffectiveModelLimit } from '../scheduler/schedulerLimitsValidation'
import {
    type ModelSettingsSnapshot,
    type ProviderSettings,
    type RoleModelPair,
    type RoleSettings,
} from './modelSettingsValidation'
import { useRoleModelForm } from './useRoleModelForm'
import type { RunModelSettingsRequest } from './useModelSettingsRequest'
import { ModelSlotFields } from './ModelSlotFields'
import './RoleModelForm.css'


export interface RoleModelFormProps {
    role: RoleSettings
    settings: ModelSettingsSnapshot
    catalogs: Record<string, string[]>
    loadingCatalogs: ReadonlySet<string>
    onRefreshCatalog: (provider: ProviderSettings) => void
    disabled: boolean
    runRequest: RunModelSettingsRequest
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
    disabled,
    runRequest,
    onSaved,
}: RoleModelFormProps) {
    const {
        primary, changePrimary, fallback, changeFallback,
        primaryMaxTokensInput, setPrimaryMaxTokensInput, fallbackMaxTokensInput, setFallbackMaxTokensInput,
        primaryId, fallbackId, primaryMaxTokens, fallbackMaxTokens, duplicate, canSave,
        saving, testingSlot, feedback, testFeedback, save, test,
    } = useRoleModelForm(role, disabled, runRequest, onSaved)
    const isBusy = disabled || saving || testingSlot !== null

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
                        onChange={changePrimary}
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
                        onChange={changeFallback}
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
