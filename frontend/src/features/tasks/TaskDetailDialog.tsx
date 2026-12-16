import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from 'react'

import { Button } from '../../shared/ui'
import { ReviewTaskDetail } from '../reviews/ReviewTaskDetail'
import './TaskDetailDialog.css'


/**
 * 네이티브 `<dialog>` 기반 작업 상세 모달(ID 복사·스크롤 초기화·닫힘 시 트리거 포커스 복원)
 *
 * @param props 작업 ID, 모달을 연 트리거 요소, 폴백 포커스 ref, SSE 리비전 및 이동/닫기 콜백
 * @returns 작업 상세 모달 `<dialog>` JSX 요소
 */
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
    const [copyFeedback, setCopyFeedback] = useState<{
        taskId: string
        status: 'copied' | 'error'
    } | null>(null)
    const copyState = copyFeedback?.taskId === taskId ? copyFeedback.status : 'idle'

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
        // 부모·하위 작업으로 이동해도 모달은 유지하고 새 작업 상세의 시작부터 표시
        contentRef.current?.scrollTo(0, 0)
        headingRef.current?.focus({ preventScroll: true })
    }, [taskId])

    useEffect(() => {
        if (!copyFeedback) return
        const timer = window.setTimeout(() => setCopyFeedback(null), 2000)
        return () => window.clearTimeout(timer)
    }, [copyFeedback])

    async function handleCopyId() {
        if (!navigator.clipboard?.writeText) {
            setCopyFeedback({ taskId, status: 'error' })
            return
        }
        try {
            await navigator.clipboard.writeText(taskId)
            setCopyFeedback({ taskId, status: 'copied' })
        } catch {
            setCopyFeedback({ taskId, status: 'error' })
        }
    }

    return (
        <dialog
            className="task-detail-dialog"
            aria-labelledby="task-detail-title"
            ref={dialogRef}
            onClick={(event) => {
                if (event.target === dialogRef.current) {
                    onDismiss()
                }
            }}
            onCancel={(event) => {
                event.preventDefault()
                onDismiss()
            }}
        >
            <header className="task-detail-dialog-header">
                <div className="task-detail-dialog-heading-group">
                    <h2 id="task-detail-title" tabIndex={-1} ref={headingRef}>작업 상세</h2>
                    <span className="task-detail-dialog-id-chip" title={taskId}>
                        #{taskId.slice(0, 8)}
                    </span>
                    <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => { void handleCopyId() }}
                        aria-label={`작업 ID ${taskId} 복사`}
                    >
                        {copyState === 'copied' ? 'ID 복사됨' : copyState === 'error' ? '복사 실패' : 'ID 복사'}
                    </Button>
                    <span className="sr-only" role="status" aria-live="polite">
                        {copyState === 'copied'
                            ? '작업 ID를 클립보드에 복사했습니다.'
                            : copyState === 'error'
                                ? '작업 ID를 복사하지 못했습니다.'
                                : ''}
                    </span>
                </div>
                <div className="task-detail-dialog-actions">
                    <Button variant="secondary" size="sm" onClick={onDismiss}>
                        닫기
                    </Button>
                </div>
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
