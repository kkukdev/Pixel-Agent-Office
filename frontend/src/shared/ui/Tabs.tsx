import { useRef, type KeyboardEvent, type ReactNode } from 'react'

import './Tabs.css'


export type TabsVariant = 'underline' | 'segmented' | 'pills'

export interface TabOption<T extends string> {
    value: T
    label: ReactNode
    badge?: ReactNode
    badgeTone?: 'default' | 'warning'
    tone?: 'default' | 'warning'
    disabled?: boolean
    controlsId?: string
}

export interface TabsProps<T extends string> {
    options: readonly TabOption<T>[]
    value: T
    onChange: (value: T) => void
    ariaLabel: string
    variant?: TabsVariant
    className?: string
}


/**
 * 방향키·Home·End 키보드 탐색을 지원하는 ARIA `tablist` 공통 탭 컴포넌트
 *
 * @param props 탭 옵션 목록·현재 값·변경 콜백·접근성 라벨 및 스타일 변형
 * @returns 탭 목록 컨테이너 JSX 요소
 */
export function Tabs<T extends string>({
    options,
    value,
    onChange,
    ariaLabel,
    variant = 'segmented',
    className,
}: TabsProps<T>) {
    const tabRefs = useRef<Array<HTMLButtonElement | null>>([])

    function focusEnabledOption(startIndex: number, step: 1 | -1) {
        const count = options.length
        if (count === 0) return

        for (let offset = 0; offset < count; offset++) {
            const nextIndex = (startIndex + offset * step + count) % count
            const candidate = options[nextIndex]
            if (candidate && !candidate.disabled) {
                onChange(candidate.value)
                tabRefs.current[nextIndex]?.focus()
                return
            }
        }
    }

    function handleKeyDown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
        if (event.key === 'ArrowRight') {
            event.preventDefault()
            focusEnabledOption(index + 1, 1)
        } else if (event.key === 'ArrowLeft') {
            event.preventDefault()
            focusEnabledOption(index - 1, -1)
        } else if (event.key === 'Home') {
            event.preventDefault()
            focusEnabledOption(0, 1)
        } else if (event.key === 'End') {
            event.preventDefault()
            focusEnabledOption(options.length - 1, -1)
        }
    }

    const classes = ['ui-tabs', `ui-tabs--${variant}`, className ?? '']
        .filter(Boolean)
        .join(' ')

    return (
        <div className={classes} role="tablist" aria-label={ariaLabel}>
            {options.map((option, index) => {
                const selected = option.value === value
                const tabClass = [
                    'ui-tab',
                    option.tone === 'warning' ? 'ui-tab--warning' : '',
                ]
                    .filter(Boolean)
                    .join(' ')

                return (
                    <button
                        key={option.value}
                        ref={(node) => {
                            tabRefs.current[index] = node
                        }}
                        type="button"
                        role="tab"
                        className={tabClass}
                        aria-selected={selected}
                        aria-controls={option.controlsId}
                        tabIndex={selected ? 0 : -1}
                        disabled={option.disabled}
                        onClick={() => {
                            if (!option.disabled && !selected) onChange(option.value)
                        }}
                        onKeyDown={(event) => handleKeyDown(event, index)}
                    >
                        <span>{option.label}</span>
                        {option.badge !== undefined && option.badge !== null && (
                            <span
                                className={`ui-tab-badge${option.badgeTone === 'warning' ? ' ui-tab-badge--warning' : ''}`}
                            >
                                {option.badge}
                            </span>
                        )}
                    </button>
                )
            })}
        </div>
    )
}
