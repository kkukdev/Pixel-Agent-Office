import { useId, useRef, type KeyboardEvent } from 'react'

import './PermissionModeSelector.css'


export type PermissionMode = 'A' | 'B' | 'C'

interface PermissionOptionMeta {
    value: PermissionMode
    title: string
    description: string
    tone: 'safe' | 'default' | 'caution'
}

const PERMISSION_OPTIONS: readonly PermissionOptionMeta[] = [
    {
        value: 'A',
        title: '승인형',
        description: '조사·계획·제안 위주로 실행하며, 코드 변경·푸시·외부 게시는 매번 관리자 승인을 요청합니다.',
        tone: 'safe',
    },
    {
        value: 'B',
        title: '반자율형',
        description: '기본 권장 모드입니다. 허용된 도구로 분석·구현·리뷰를 진행하고 중요 조치에만 승인을 요청합니다.',
        tone: 'default',
    },
    {
        value: 'C',
        title: '자율형',
        description: '주의: 사전 허용된 저장소·행동 범위 안에서 자율 실행합니다. 저장소 격리와 필수 경계는 유지됩니다.',
        tone: 'caution',
    },
]


/**
 * 작업 권한 모드(A 승인형·B 반자율형·C 자율형)를 키보드 방향키 탐색 가능한 라디오 그룹으로 선택하는 컴포넌트
 *
 * @param props 선택된 권한 모드, 변경 콜백, 비활성 여부 및 그룹 라벨
 * @returns 권한 모드 선택기 JSX 요소
 */
export function PermissionModeSelector({
    value,
    onChange,
    disabled = false,
    label = '권한 모드',
}: {
    value: PermissionMode
    onChange: (mode: PermissionMode) => void
    disabled?: boolean
    label?: string
}) {
    const labelId = useId()
    const captionId = useId()
    const optionRefs = useRef<Array<HTMLButtonElement | null>>([])
    const activeOption = PERMISSION_OPTIONS.find((item) => item.value === value) ?? PERMISSION_OPTIONS[1]

    function handleKeyDown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
        if (disabled) return

        // ARIA radiogroup roving tabindex 규칙에 따라 방향키로 순환 선택
        let nextIndex: number | null = null
        if (event.key === 'ArrowRight' || event.key === 'ArrowDown') {
            nextIndex = (index + 1) % PERMISSION_OPTIONS.length
        } else if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') {
            nextIndex = (index - 1 + PERMISSION_OPTIONS.length) % PERMISSION_OPTIONS.length
        }

        if (nextIndex !== null) {
            event.preventDefault()
            onChange(PERMISSION_OPTIONS[nextIndex].value)
            optionRefs.current[nextIndex]?.focus()
        }
    }

    return (
        <div className={`permission-mode-selector${disabled ? ' permission-mode-selector--disabled' : ''}`}>
            <span id={labelId} className="permission-mode-label">
                {label}
            </span>

            <div
                className="permission-mode-group"
                role="radiogroup"
                aria-labelledby={labelId}
                aria-describedby={captionId}
                aria-disabled={disabled || undefined}
            >
                {PERMISSION_OPTIONS.map((option, index) => {
                    const checked = option.value === value
                    const toneClass = option.tone !== 'default'
                        ? ` permission-mode-option--${option.tone}`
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
                            className={`permission-mode-option${toneClass}`}
                            onClick={() => onChange(option.value)}
                            onKeyDown={(event) => handleKeyDown(event, index)}
                        >
                            <span className="permission-mode-code">{option.value}</span>
                            <span className="permission-mode-name">{option.title}</span>
                        </button>
                    )
                })}
            </div>

            <p
                id={captionId}
                className={`permission-mode-caption${
                    activeOption.tone !== 'default' ? ` permission-mode-caption--${activeOption.tone}` : ''
                }`}
            >
                {activeOption.description}
            </p>
        </div>
    )
}
