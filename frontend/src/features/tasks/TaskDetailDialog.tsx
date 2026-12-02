import { useLayoutEffect, useRef, type RefObject } from 'react'

import { ReviewTaskDetail } from '../reviews/ReviewTaskDetail'


export function TaskDetailDialog({
    taskId,
    trigger,
    fallbackFocusRef,
    eventRevision,
    onSelectTask,
    onDismiss,
}: {
    taskId: string
    trigger: HTMLElement | null
    fallbackFocusRef: RefObject<HTMLElement | null>
    eventRevision: number
    onSelectTask: (taskId: string) => void
    onDismiss: () => void
}) {
    const dialogRef = useRef<HTMLDialogElement>(null)
    const headingRef = useRef<HTMLHeadingElement>(null)
    const contentRef = useRef<HTMLDivElement>(null)

    useLayoutEffect(() => {
        const dialog = dialogRef.current
        if (!dialog) return
        const fallback = fallbackFocusRef.current
        dialog.showModal()

        return () => {
            dialog.close()
            if (trigger?.isConnected) trigger.focus({ preventScroll: true })
            if (!trigger || document.activeElement !== trigger) {
                fallback?.focus({ preventScroll: true })
            }
        }
    }, [trigger, fallbackFocusRef])

    useLayoutEffect(() => {
        // 부모·하위 작업으로 이동해도 모달은 유지하고, 새 작업 상세의 시작부터 보여 준다.
        contentRef.current?.scrollTo(0, 0)
        headingRef.current?.focus({ preventScroll: true })
    }, [taskId])

    return (
        <dialog
            className="task-detail-dialog"
            aria-labelledby="task-detail-title"
            ref={dialogRef}
            onCancel={(event) => {
                event.preventDefault()
                onDismiss()
            }}
        >
            <header className="task-detail-dialog-header">
                <h2 id="task-detail-title" tabIndex={-1} ref={headingRef}>작업 상세</h2>
                <button type="button" onClick={onDismiss}>닫기</button>
            </header>
            <div className="task-detail-dialog-content" ref={contentRef}>
                <ReviewTaskDetail
                    key={taskId}
                    taskId={taskId}
                    eventRevision={eventRevision}
                    onSelectTask={onSelectTask}
                />
            </div>
        </dialog>
    )
}
