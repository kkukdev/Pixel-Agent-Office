import { useId, useRef, useState } from 'react'

import { Badge, Button } from '../../../shared/ui'
import {
    CUSTOM_MODEL_OPTION,
    MAX_MODEL_MAX_TOKENS,
    MAX_TOKENS_PRESETS,
    MIN_MODEL_MAX_TOKENS,
    normalizedModelId,
    type ModelConfig,
    type ParsedMaxTokens,
    type ProviderSettings,
} from './modelSettingsValidation'


export interface ModelSlotFieldsProps {
    slot: 'primary' | 'fallback'
    label: string
    model: ModelConfig | null
    maxTokensInput: string
    parsedMaxTokens: ParsedMaxTokens
    providers: ProviderSettings[]
    catalogIds: string[]
    isLoadingCatalog: boolean
    onRefreshCatalog: (provider: ProviderSettings) => void
    optional?: boolean
    isTesting: boolean
    onChange: (model: ModelConfig | null, resetMaxTokens?: boolean) => void
    onMaxTokensInputChange: (value: string) => void
    onTest: (model: ModelConfig) => Promise<void>
}


/**
 * 역할의 주 모델 또는 예비 모델 슬롯 편집기(공급자·카탈로그 검색·직접 입력·max_tokens·응답 테스트)
 *
 * @param props 슬롯 정보, 모델 초안, 공급자 카탈로그 및 변경·테스트 콜백
 * @returns 모델 슬롯 카드 JSX 요소
 */
export function ModelSlotFields({
    slot,
    label,
    model,
    maxTokensInput,
    parsedMaxTokens,
    providers,
    catalogIds,
    isLoadingCatalog,
    onRefreshCatalog,
    optional = false,
    isTesting,
    onChange,
    onMaxTokensInputChange,
    onTest,
}: ModelSlotFieldsProps) {
    const providerId = useId()
    const catalogSelectId = useId()
    const catalogFilterId = useId()
    const modelInputId = useId()
    const maxTokensInputId = useId()
    const maxTokensHintId = useId()
    const modelInputRef = useRef<HTMLInputElement>(null)
    const [filterQuery, setFilterQuery] = useState('')
    const provider = providers.find((entry) => entry.provider_id === model?.provider)

    const trimmedQuery = filterQuery.trim().toLowerCase()
    const filteredCatalogIds = trimmedQuery
        ? catalogIds.filter((id) => id.toLowerCase().includes(trimmedQuery))
        : catalogIds

    const currentModelId = model ? normalizedModelId(model) : ''
    const isInFilteredCatalog = Boolean(currentModelId && filteredCatalogIds.includes(currentModelId))
    const isInFullCatalog = Boolean(currentModelId && catalogIds.includes(currentModelId))

    return (
        <div className={`model-slot-card${slot === 'primary' ? ' model-slot-card--primary' : ''}`}>
            <header className="model-slot-header">
                <h3 className="model-slot-title">{label}</h3>
                <Badge tone={slot === 'primary' ? 'brand' : 'neutral'}>
                    {slot === 'primary' ? '필수 · 기본 호출' : '선택 · 실패 시 전환'}
                </Badge>
            </header>

            <div className="model-slot-fields">
                <div className="settings-field">
                    <label htmlFor={providerId}>공급자</label>
                    <select
                        id={providerId}
                        value={model?.provider ?? ''}
                        onChange={(event) => {
                            const id = event.target.value
                            setFilterQuery('')
                            onChange(id ? { provider: id, model_id: '', max_tokens: null } : null, true)
                        }}
                    >
                        {optional && <option value="">사용 안 함</option>}
                        {providers.map((entry) => (
                            <option key={entry.provider_id} value={entry.provider_id}>
                                {entry.label}{entry.key_configured ? '' : ' (키 미설정)'}
                            </option>
                        ))}
                    </select>
                </div>

                {model ? (
                    <>
                        <div className="settings-field">
                            <div className="settings-field-label-row">
                                <label htmlFor={catalogSelectId}>후보 모델 선택</label>
                                <span className="settings-field-meta">
                                    {catalogIds.length > 0 && (
                                        <span>
                                            {trimmedQuery
                                                ? `검색 ${filteredCatalogIds.length} / ${catalogIds.length}개`
                                                : `전체 ${catalogIds.length}개`}
                                        </span>
                                    )}
                                    {provider?.key_configured && (
                                        <Button
                                            variant="ghost"
                                            size="sm"
                                            disabled={isLoadingCatalog}
                                            isLoading={isLoadingCatalog}
                                            onClick={() => onRefreshCatalog(provider)}
                                        >
                                            {isLoadingCatalog ? '불러오는 중…' : (catalogIds.length > 0 ? '목록 새로고침' : '목록 불러오기')}
                                        </Button>
                                    )}
                                </span>
                            </div>

                            {catalogIds.length > 0 ? (
                                <div className="model-catalog-picker">
                                    {catalogIds.length > 12 && (
                                        <input
                                            id={catalogFilterId}
                                            className="model-catalog-search"
                                            type="search"
                                            aria-label={`${label} 후보 검색`}
                                            placeholder="모델 이름 필터 (예: kimi, nemotron, gpt, gemini)"
                                            value={filterQuery}
                                            onChange={(event) => setFilterQuery(event.target.value)}
                                        />
                                    )}
                                    <select
                                        id={catalogSelectId}
                                        value={isInFilteredCatalog ? currentModelId : CUSTOM_MODEL_OPTION}
                                        onChange={(event) => {
                                            const nextValue = event.target.value
                                            if (nextValue === CUSTOM_MODEL_OPTION) {
                                                modelInputRef.current?.focus()
                                                return
                                            }
                                            onChange({ ...model, model_id: nextValue })
                                        }}
                                    >
                                        <option value={CUSTOM_MODEL_OPTION}>
                                            {currentModelId
                                                ? (isInFullCatalog
                                                    ? '다른 모델 선택 또는 아래에서 직접 입력'
                                                    : `직접 입력 사용 (${currentModelId})`)
                                                : '목록에서 모델을 선택해 주세요'}
                                        </option>
                                        {filteredCatalogIds.map((id) => (
                                            <option key={id} value={id}>{id}</option>
                                        ))}
                                    </select>
                                </div>
                            ) : (
                                <p className="settings-field-hint">
                                    {isLoadingCatalog
                                        ? `${provider?.label ?? '공급자'} 모델 목록을 자동으로 불러오는 중입니다…`
                                        : provider?.key_configured
                                            ? '조회된 후보가 없습니다. 목록 불러오기를 누르거나 아래에 모델 ID를 직접 입력해 주세요.'
                                            : '상단에서 API 키를 등록하면 공급자 모델 목록을 바로 선택할 수 있습니다. (직접 입력 가능)'}
                                </p>
                            )}
                        </div>

                        <div className="settings-field">
                            <label htmlFor={modelInputId}>{label} ID (직접 입력 가능)</label>
                            <input
                                ref={modelInputRef}
                                id={modelInputId}
                                value={model.model_id}
                                placeholder="예: moonshotai/kimi-k3.1-pro"
                                onChange={(event) => onChange({ ...model, model_id: event.target.value })}
                                required
                                maxLength={200}
                            />
                            {catalogIds.length > 0 && currentModelId && !isInFullCatalog && (
                                <p className="settings-field-hint">
                                    카탈로그 목록에 없는 최신·프리뷰 모델 ID를 직접 입력 중입니다. 그대로 테스트 및 저장할 수 있습니다.
                                </p>
                            )}
                        </div>

                        <div className="settings-field">
                            <div className="settings-field-label-row">
                                <label htmlFor={maxTokensInputId}>최대 출력 토큰 (max_tokens · 선택)</label>
                                <Badge tone={parsedMaxTokens.valid && parsedMaxTokens.value !== null ? 'creative' : 'neutral'} mono>
                                    {parsedMaxTokens.valid && parsedMaxTokens.value !== null
                                        ? `${parsedMaxTokens.value.toLocaleString()} tok`
                                        : '기본값 자동'}
                                </Badge>
                            </div>

                            <div className="model-max-tokens-presets" role="group" aria-label={`${label} max_tokens 빠른 프리셋`}>
                                {MAX_TOKENS_PRESETS.map((preset) => {
                                    const pressed = parsedMaxTokens.valid && parsedMaxTokens.value === preset.value
                                    return (
                                        <button
                                            key={preset.label}
                                            type="button"
                                            className="model-preset-chip"
                                            aria-pressed={pressed}
                                            onClick={() => onMaxTokensInputChange(preset.value === null ? '' : String(preset.value))}
                                        >
                                            {preset.label}
                                        </button>
                                    )
                                })}
                            </div>

                            <input
                                id={maxTokensInputId}
                                type="number"
                                min={MIN_MODEL_MAX_TOKENS}
                                max={MAX_MODEL_MAX_TOKENS}
                                step={1}
                                placeholder="비워 두면 기본값(일반 4096 · EXAONE 8192) 적용"
                                value={maxTokensInput}
                                aria-invalid={!parsedMaxTokens.valid || undefined}
                                aria-describedby={maxTokensHintId}
                                onChange={(event) => onMaxTokensInputChange(event.target.value)}
                            />

                            {!parsedMaxTokens.valid ? (
                                <p id={maxTokensHintId} className="settings-field-error" role="alert">
                                    {parsedMaxTokens.message}
                                </p>
                            ) : (
                                <p id={maxTokensHintId} className="settings-field-hint">
                                    추론 모델(예: kimi-k3.1-pro, EXAONE)은 추론 토큰과 최종 답변이 max_tokens를 함께 사용하므로 8,192~16,384 이상 지정을 권장합니다.
                                </p>
                            )}
                        </div>
                    </>
                ) : (
                    <p className="model-slot-empty">
                        예비 모델을 사용하지 않도록 설정되어 있습니다. 필요할 때 공급자를 선택해 Fallback 모델을 지정할 수 있습니다.
                    </p>
                )}
            </div>

            {model && (
                <div className="model-slot-footer">
                    <span className="model-slot-key-hint">
                        {provider && !provider.key_configured ? `${provider.label} API 키가 미설정 상태입니다.` : ''}
                    </span>
                    <Button
                        variant="secondary"
                        size="sm"
                        disabled={!provider?.key_configured || !normalizedModelId(model) || !parsedMaxTokens.valid}
                        isLoading={isTesting}
                        onClick={() => void onTest(model)}
                    >
                        {isTesting ? '응답 확인 중…' : `${label} 테스트`}
                    </Button>
                </div>
            )}
        </div>
    )
}
