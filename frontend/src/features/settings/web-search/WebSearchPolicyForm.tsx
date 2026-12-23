import { useId } from 'react'

import { AlertBanner, Badge, Button } from '../../../shared/ui'
import { SearchPresetGroup, WebSearchBudgetSections } from './WebSearchBudgetSections'
import { WebSearchRoleDefaultsSection } from './WebSearchRoleDefaultsSection'
import {
    MAX_RESULTS_PRESETS,
    TIMEOUT_PRESETS,
    type RoleSearchPolicy,
    type SearchPolicyDraft,
    type SearchPolicyValidation,
    type SearchProviderId,
    type WebSearchMode,
} from './webSearchValidation'


export interface WebSearchPolicyFormProps {
    roles: readonly RoleSearchPolicy[]
    draft: SearchPolicyDraft
    validation: SearchPolicyValidation
    disabled: boolean
    savingPolicy: boolean
    feedback: { error: boolean; text: string } | null
    onUpdatePolicy: (patch: Partial<SearchPolicyDraft>) => void
    onChangeExtractCharsPerUrl: (value: number) => void
    onChangeMaxRounds: (value: number) => void
    onChangeRoleDefault: (roleId: string, mode: WebSearchMode) => void
    onSubmit: () => void
}


/**
 * 웹 검색 우선순위, 본문 추출·다회전 예산 및 역할별 기본 검색 모드 편집 폼
 *
 * @param props 역할 목록, 정책 초안, 검증 결과 및 저장 핸들러
 * @returns 웹 검색 정책 폼 JSX 요소
 */
export function WebSearchPolicyForm({
    roles,
    draft,
    validation,
    disabled,
    savingPolicy,
    feedback,
    onUpdatePolicy,
    onChangeExtractCharsPerUrl,
    onChangeMaxRounds,
    onChangeRoleDefault,
    onSubmit,
}: WebSearchPolicyFormProps) {
    const prioritySelectId = useId()
    const { errors } = validation

    return (
        <form
            className="web-search-policy-card"
            onSubmit={(event) => {
                event.preventDefault()
                onSubmit()
            }}
        >
            <fieldset className="role-model-fieldset" disabled={disabled}>
                <div className="concurrency-summary-header">
                    <h3 className="concurrency-summary-title">검색 정책 및 역할별 기본 모드</h3>
                    <Badge tone="brand" mono>
                        {draft.primaryProvider === 'tavily' ? 'Tavily → Brave' : 'Brave → Tavily'}
                    </Badge>
                </div>

                <section className="web-search-policy-section" aria-label="기본 검색 설정">
                    <header className="web-search-section-header">
                        <div className="web-search-section-heading">
                            <h4 className="web-search-section-title">기본 검색 설정</h4>
                            <p className="settings-field-hint">
                                기본 검색 공급자 우선순위와 단일 검색 호출당 결과 수·제한 시간을 설정합니다.
                            </p>
                        </div>
                    </header>

                    <div className="web-search-policy-grid">
                        <div className="settings-field">
                            <label htmlFor={prioritySelectId}>기본 검색 공급자 우선순위</label>
                            <select
                                id={prioritySelectId}
                                value={draft.primaryProvider}
                                onChange={(event) => onUpdatePolicy({
                                    primaryProvider: event.target.value as SearchProviderId,
                                })}
                            >
                                <option value="tavily">Tavily 우선 (실패 시 Brave 자동 폴백)</option>
                                <option value="brave">Brave Search 우선 (실패 시 Tavily 자동 폴백)</option>
                            </select>
                        </div>

                        <SearchPresetGroup
                            label="쿼리당 최대 결과 수"
                            presets={MAX_RESULTS_PRESETS}
                            value={draft.maxResults}
                            formatOption={(preset) => `${preset}건`}
                            onSelect={(preset) => onUpdatePolicy({ maxResults: preset })}
                        />

                        <SearchPresetGroup
                            label="검색 제한 시간"
                            presets={TIMEOUT_PRESETS}
                            value={draft.timeoutSeconds}
                            formatOption={(preset) => `${preset}초`}
                            onSelect={(preset) => onUpdatePolicy({ timeoutSeconds: preset })}
                        />
                    </div>

                    {errors.basic && (
                        <p className="settings-field-error" role="alert">{errors.basic}</p>
                    )}
                </section>

                <WebSearchBudgetSections
                    draft={draft}
                    errors={errors}
                    onUpdatePolicy={onUpdatePolicy}
                    onChangeExtractCharsPerUrl={onChangeExtractCharsPerUrl}
                    onChangeMaxRounds={onChangeMaxRounds}
                />

                <WebSearchRoleDefaultsSection
                    roles={roles}
                    roleDefaults={draft.roleDefaults}
                    error={errors.roles}
                    onChangeRoleDefault={onChangeRoleDefault}
                />

                <div className="role-model-save-bar">
                    <p className="role-model-save-note">
                        저장 시 config/search.yaml에 반영되며 워커 재시작 없이 다음 작업부터 적용됩니다.
                    </p>
                    <Button
                        type="submit"
                        variant="primary"
                        disabled={!validation.valid || disabled}
                        isLoading={savingPolicy}
                    >
                        {savingPolicy ? '저장 중…' : '웹 검색 정책 저장'}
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
