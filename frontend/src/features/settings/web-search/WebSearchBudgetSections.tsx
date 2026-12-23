import { Badge } from '../../../shared/ui'
import {
    EXTRACT_CHARS_PER_URL_PRESETS,
    EXTRACT_MAX_URLS_PRESETS,
    EXTRACT_TOTAL_CHARS_PRESETS,
    MAX_PIPELINE_SECONDS_PRESETS,
    MAX_ROUNDS_PRESETS,
    MAX_TOTAL_QUERIES_PRESETS,
    type SearchPolicyDraft,
    type SearchPolicyErrors,
} from './webSearchValidation'


/** 웹 검색 정책 숫자 프리셋 버튼 그룹 렌더링 */
export function SearchPresetGroup({
    label,
    presets,
    value,
    formatOption,
    isOptionDisabled,
    onSelect,
}: {
    label: string
    presets: readonly number[]
    value: number
    formatOption: (preset: number) => string
    isOptionDisabled?: (preset: number) => boolean
    onSelect: (preset: number) => void
}) {
    return (
        <div className="settings-field">
            <span className="settings-field-label">{label}</span>
            <div className="model-max-tokens-presets" role="group" aria-label={label}>
                {presets.map((preset) => (
                    <button
                        key={preset}
                        type="button"
                        className="model-preset-chip"
                        disabled={isOptionDisabled?.(preset)}
                        aria-pressed={value === preset}
                        onClick={() => onSelect(preset)}
                    >
                        {formatOption(preset)}
                    </button>
                ))}
            </div>
        </div>
    )
}


export interface WebSearchBudgetSectionsProps {
    draft: SearchPolicyDraft
    errors: SearchPolicyErrors
    onUpdatePolicy: (patch: Partial<SearchPolicyDraft>) => void
    onChangeExtractCharsPerUrl: (value: number) => void
    onChangeMaxRounds: (value: number) => void
}


/**
 * 상위 결과 본문 추출 예산과 다회전 재검색 루프 제한 입력 섹션
 *
 * @param props 정책 초안, 섹션별 검증 오류 및 예산 갱신 콜백
 * @returns 본문 추출·다회전 설정 섹션 JSX 요소
 */
export function WebSearchBudgetSections({
    draft,
    errors,
    onUpdatePolicy,
    onChangeExtractCharsPerUrl,
    onChangeMaxRounds,
}: WebSearchBudgetSectionsProps) {
    return (
        <>
            <section className="web-search-policy-section" aria-label="상위 결과 본문 추출 설정">
                <header className="web-search-section-header">
                    <div className="web-search-section-heading">
                        <h4 className="web-search-section-title">상위 결과 본문 추출 (Tavily /extract)</h4>
                        <p className="settings-field-hint">
                            상위 검색 결과 페이지의 실제 본문을 발췌해 정확도를 높입니다. Tavily 키 미등록·추출 실패 시 스니펫으로 자동 폴백됩니다.
                        </p>
                    </div>
                    <div className="model-max-tokens-presets" role="group" aria-label="본문 추출 사용 여부">
                        <button
                            type="button"
                            className="model-preset-chip"
                            aria-pressed={draft.extractEnabled}
                            onClick={() => onUpdatePolicy({ extractEnabled: true })}
                        >
                            사용
                        </button>
                        <button
                            type="button"
                            className="model-preset-chip"
                            aria-pressed={!draft.extractEnabled}
                            onClick={() => onUpdatePolicy({ extractEnabled: false })}
                        >
                            끄기
                        </button>
                    </div>
                </header>

                {draft.extractEnabled && (
                    <div className="web-search-policy-grid">
                        <SearchPresetGroup
                            label="최대 추출 URL 수"
                            presets={EXTRACT_MAX_URLS_PRESETS}
                            value={draft.extractMaxUrls}
                            formatOption={(preset) => `${preset}건`}
                            onSelect={(preset) => onUpdatePolicy({ extractMaxUrls: preset })}
                        />

                        <SearchPresetGroup
                            label="URL당 본문 최대 길이"
                            presets={EXTRACT_CHARS_PER_URL_PRESETS}
                            value={draft.extractMaxCharsPerUrl}
                            formatOption={(preset) => `${preset.toLocaleString()}자`}
                            onSelect={onChangeExtractCharsPerUrl}
                        />

                        <SearchPresetGroup
                            label="전체 본문 총량 예산"
                            presets={EXTRACT_TOTAL_CHARS_PRESETS}
                            value={draft.extractTotalMaxChars}
                            formatOption={(preset) => `${preset.toLocaleString()}자`}
                            isOptionDisabled={(preset) => preset < draft.extractMaxCharsPerUrl}
                            onSelect={(preset) => onUpdatePolicy({ extractTotalMaxChars: preset })}
                        />
                    </div>
                )}

                {errors.extract && (
                    <p className="settings-field-error" role="alert">{errors.extract}</p>
                )}
            </section>

            <section className="web-search-policy-section" aria-label="다회전 재검색 루프 설정">
                <header className="web-search-section-header">
                    <div className="web-search-section-heading">
                        <h4 className="web-search-section-title">다회전 재검색 루프</h4>
                        <p className="settings-field-hint">
                            1회는 단일 검색만 수행하며, 2~3회는 1차 결과를 검토해 부족한 정보를 자동으로 추가 검색합니다.
                        </p>
                    </div>
                    <Badge tone="neutral" mono>
                        최대 {draft.maxRounds}회전 · 총 {draft.maxTotalQueries}쿼리 · {draft.maxPipelineSeconds}초
                    </Badge>
                </header>

                <div className="web-search-policy-grid">
                    <SearchPresetGroup
                        label="최대 재검색 회전 수"
                        presets={MAX_ROUNDS_PRESETS}
                        value={draft.maxRounds}
                        formatOption={(preset) => `${preset}회`}
                        onSelect={onChangeMaxRounds}
                    />

                    <SearchPresetGroup
                        label="작업당 총 쿼리 상한"
                        presets={MAX_TOTAL_QUERIES_PRESETS}
                        value={draft.maxTotalQueries}
                        formatOption={(preset) => `${preset}건`}
                        isOptionDisabled={(preset) => preset < draft.maxRounds}
                        onSelect={(preset) => onUpdatePolicy({ maxTotalQueries: preset })}
                    />

                    <SearchPresetGroup
                        label="조사 파이프라인 시간 예산"
                        presets={MAX_PIPELINE_SECONDS_PRESETS}
                        value={draft.maxPipelineSeconds}
                        formatOption={(preset) => `${preset}초`}
                        onSelect={(preset) => onUpdatePolicy({ maxPipelineSeconds: preset })}
                    />
                </div>

                {errors.multiRound && (
                    <p className="settings-field-error" role="alert">{errors.multiRound}</p>
                )}
            </section>
        </>
    )
}
