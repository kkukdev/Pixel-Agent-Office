import type { ComponentPropsWithRef } from 'react'

import './Button.css'


export type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'success' | 'danger'
export type ButtonSize = 'sm' | 'md'

export interface ButtonProps extends ComponentPropsWithRef<'button'> {
    variant?: ButtonVariant
    size?: ButtonSize
    fullWidth?: boolean
    isLoading?: boolean
}


/**
 * 픽셀 베벨 스타일과 로딩 비활성화 처리를 제공하는 공통 버튼
 *
 * @param props 스타일 변형·크기·전체 너비·로딩 여부 및 기본 button 속성
 * @returns 버튼 JSX 요소
 */
export function Button({
    variant = 'secondary',
    size = 'md',
    fullWidth = false,
    isLoading = false,
    type = 'button',
    disabled,
    className,
    children,
    ...rest
}: ButtonProps) {
    const classes = [
        'ui-button',
        `ui-button--${variant}`,
        size === 'sm' ? 'ui-button--sm' : '',
        fullWidth ? 'ui-button--full' : '',
        className ?? '',
    ]
        .filter(Boolean)
        .join(' ')

    return (
        <button
            type={type}
            className={classes}
            disabled={disabled || isLoading}
            aria-busy={isLoading || undefined}
            {...rest}
        >
            {children}
        </button>
    )
}
