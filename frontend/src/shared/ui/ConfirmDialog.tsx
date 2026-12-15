import { useId, useLayoutEffect, useRef, type ReactNode } from 'react'

import { Button } from './Button'
import './ConfirmDialog.css'


export interface ConfirmDialogProps {
    open: boolean
    title: ReactNode
    description: ReactNode
    confirmLabel?: string
    cancelLabel?: string
    confirmVariant?: 'danger' | 'primary'
    isPending?: boolean
    onConfirm: () => void
    onCancel: () => void
}


export function ConfirmDialog({
    open,
    title,
    description,
    confirmLabel = '확인',
    cancelLabel = '취소',
    confirmVariant = 'danger',
    isPending = false,
    onConfirm,
    onCancel,
}: ConfirmDialogProps) {
    const titleId = useId()
    const descriptionId = useId()
    const dialogRef = useRef<HTMLDialogElement>(null)
    const cancelButtonRef = useRef<HTMLButtonElement>(null)

    useLayoutEffect(() => {
        if (!open) return

        const dialog = dialogRef.current
        if (!dialog) return

        const previousActive = document.activeElement instanceof HTMLElement
            ? document.activeElement
            : null

        if (!dialog.open) dialog.showModal()
        cancelButtonRef.current?.focus({ preventScroll: true })

        return () => {
            if (dialog.open) dialog.close()
            if (previousActive?.isConnected) {
                previousActive.focus({ preventScroll: true })
            }
        }
    }, [open])

    if (!open) return null

    return (
        <dialog
            ref={dialogRef}
            className="ui-confirm-dialog"
            aria-labelledby={titleId}
            aria-describedby={descriptionId}
            onCancel={(event) => {
                event.preventDefault()
                if (!isPending) onCancel()
            }}
        >
            <header className="ui-confirm-dialog-header">
                <h2 id={titleId} className="ui-confirm-dialog-title">
                    {title}
                </h2>
            </header>
            <div id={descriptionId} className="ui-confirm-dialog-body">
                {description}
            </div>
            <footer className="ui-confirm-dialog-actions">
                <Button
                    ref={cancelButtonRef}
                    variant="secondary"
                    disabled={isPending}
                    onClick={onCancel}
                >
                    {cancelLabel}
                </Button>
                <Button
                    variant={confirmVariant}
                    isLoading={isPending}
                    onClick={onConfirm}
                >
                    {confirmLabel}
                </Button>
            </footer>
        </dialog>
    )
}
