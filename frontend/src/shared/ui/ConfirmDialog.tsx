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


/**
 * 네이티브 `<dialog>` 기반 공통 확인 모달(열림 시 취소 버튼 우선 포커스, 닫힘 시 이전 포커스 복원)
 *
 * @param props 열림 상태·제목·설명·버튼 라벨·진행 중 상태 및 확인/취소 콜백
 * @returns 확인 다이얼로그 요소 또는 닫힘 시 null
 */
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
