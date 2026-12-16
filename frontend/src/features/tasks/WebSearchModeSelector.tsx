import { useId, useRef, type KeyboardEvent } from 'react'

import { WEB_SEARCH_MODE_LABELS, type WebSearchMode } from './webSearchMode'
import './WebSearchModeSelector.css'


interface WebSearchOptionMeta {
    value: WebSearchMode
    title: string
    description: string
}

const WEB_SEARCH_OPTIONS: readonly WebSearchOptionMeta[] = [
    {
        value: 'auto',
        title: '자동 판단',
        description: '최신 정보나 공식 문서 확인이 필요할 때만 검색어를 생성해 웹 검색을 수행합니다.',
    },
    {
        value: 'on',
        title: '항상 사용',
        description: '작업 시작 시 웹 검색으로 최신 자료를 수집하고 결과 하단에 참고 출처를 첨부합니다.',
    },
    {
        value: 'off',
        title: '사용 안 함',
        description: '외부 웹 검색 없이 전달된 자료와 모델 지식만으로 응답합니다.',
    },
]


/**
 * 작업·정기 리서치·PR 리뷰의 웹 검색 모드(자동 판단·항상 사용·사용 안 함) 선택 컴포넌트
 *
 * @param props 선택된 모드, 변경 콜백, 역할 기본값, 검색 키 등록 여부 및 비활성 여부
 * @returns 웹 검색 모드 선택기 JSX 요소
 */
export function WebSearchModeSelector({
    value,
    onChange,
    roleDefault,
    hasConfiguredProvider = null,
    disabled = false,
    label = '웹 검색',
}: {
    value: WebSearchMode
    onChange: (mode: WebSearchMode) => void
    roleDefault?: WebSearchMode
    hasConfiguredProvider?: boolean | null
    disabled?: boolean
    label?: string
}) {
    const labelId = useId()
    const captionId = useId()
    const optionRefs = useRef<Array<HTMLButtonElement | null>>([])
    const activeOption = WEB_SEARCH_OPTIONS.find((item) => item.value === value) ?? WEB_SEARCH_OPTIONS[0]

    function handleKeyDown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
        if (disabled) return

        let nextIndex: number | null = null
        if (event.key === 'ArrowRight' || event.key === 'ArrowDown') {
            nextIndex = (index + 1) % WEB_SEARCH_OPTIONS.length
        } else if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') {
            nextIndex = (index - 1 + WEB_SEARCH_OPTIONS.length) % WEB_SEARCH_OPTIONS.length
        }

        if (nextIndex !== null) {
            event.preventDefault()
            onChange(WEB_SEARCH_OPTIONS[nextIndex].value)
            optionRefs.current[nextIndex]?.focus()
        }
    }

    const showMissingKeyHint = hasConfiguredProvider === false && value !== 'off'

    return (
        <div className={`web-search-mode-selector${disabled ? ' web-search-mode-selector--disabled' : ''}`}>
            <div className="web-search-mode-header">
                <span id={labelId} className="web-search-mode-label">
                    {label}
                </span>
                {roleDefault && (
                    <span className="web-search-mode-default-hint">
                        역할 기본값: {WEB_SEARCH_MODE_LABELS[roleDefault]}
                    </span>
                )}
            </div>

            <div
                className="web-search-mode-group"
                role="radiogroup"
                aria-labelledby={labelId}
                aria-describedby={captionId}
                aria-disabled={disabled || undefined}
            >
                {WEB_SEARCH_OPTIONS.map((option, index) => {
                    const checked = option.value === value
                    const toneClass = option.value !== 'auto'
                        ? ` web-search-mode-option--${option.value}`
                        : ''

                    return (
                        <button
                            key={option.value}
                            ref={(node) => {
                                optionRefs.current[index] = node
                            }}
                            type="button"
                            role="radio"
                            aria-checked={checked}
                            tabIndex={checked ? 0 : -1}
                            disabled={disabled}
                            className={`web-search-mode-option${toneClass}`}
                            onClick={() => onChange(option.value)}
                            onKeyDown={(event) => handleKeyDown(event, index)}
                        >
                            {option.title}
                        </button>
                    )
                })}
            </div>

            <p
                id={captionId}
                className={`web-search-mode-caption${
                    showMissingKeyHint
                        ? ' web-search-mode-caption--warning'
                        : value === 'on'
                            ? ' web-search-mode-caption--on'
                            : ''
                }`}
            >
                {showMissingKeyHint
                    ? '웹 검색 API 키가 아직 등록되지 않았습니다. 설정 화면에서 Tavily 또는 Brave 키를 등록하기 전에는 검색을 건너뛰고 모델 응답만 생성합니다.'
                    : activeOption.description}
            </p>
        </div>
    )
}
