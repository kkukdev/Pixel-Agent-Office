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
