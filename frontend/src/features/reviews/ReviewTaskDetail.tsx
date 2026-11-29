import { useEffect, useState } from 'react'


type ReviewTask = {
    task_id: string
    status: string
    result_markdown: string | null
    error_code: string | null
}

type DetailState =
    | { status: 'loading' }
    | { status: 'ready'; task: ReviewTask }
    | { status: 'error'; message: string }


const statusLabels: Record<string, string> = {
    queued: '대기 중',
    running: '실행 중',
    completed: '완료',
    failed: '실패',
}


export function ReviewTaskDetail({ taskId }: { taskId: string }) {
    const [detail, setDetail] = useState<DetailState>({ status: 'loading' })
    const [refreshCount, setRefreshCount] = useState(0)

    useEffect(() => {
        const controller = new AbortController()

        async function loadTask() {
            try {
                const response = await fetch(`/api/tasks/${encodeURIComponent(taskId)}`, {
                    signal: controller.signal,
                    cache: 'no-store',
                })

                if (response.status === 401) {
                    throw new Error('GitHub 계정을 다시 연결해 주세요.')
                }
                if (response.status === 404) {
                    throw new Error('작업을 찾을 수 없습니다.')
                }
                if (!response.ok) {
                    throw new Error('작업 상태를 불러오지 못했습니다.')
                }

                const task: ReviewTask = await response.json()
                if (
                    task?.task_id !== taskId
                    || typeof task.status !== 'string'
                    || (task.result_markdown !== null && typeof task.result_markdown !== 'string')
                    || (task.error_code !== null && typeof task.error_code !== 'string')
                ) {
                    throw new Error('작업 상세 응답 형식이 올바르지 않습니다.')
                }

                if (!controller.signal.aborted) {
                    setDetail({ status: 'ready', task })
                }
            } catch (error) {
                if (!controller.signal.aborted) {
                    setDetail({
                        status: 'error',
                        message: error instanceof Error
                            ? error.message
                            : '작업 상태를 불러오지 못했습니다.',
                    })
                }
            }
        }

        void loadTask()
        return () => controller.abort()
    }, [taskId, refreshCount])

    function refreshTask() {
        setDetail({ status: 'loading' })
        setRefreshCount((count) => count + 1)
    }

    return (
        <section aria-label="리뷰 작업 상세">
            <p>작업 ID {taskId}</p>
            <button
                type="button"
                onClick={refreshTask}
                disabled={detail.status === 'loading'}
            >
                상태 새로고침
            </button>

            {detail.status === 'loading' && <p role="status">작업 상태를 확인하는 중입니다.</p>}
            {detail.status === 'error' && <p role="alert">{detail.message}</p>}
            {detail.status === 'ready' && (
                <>
                    <p role="status">상태 {statusLabels[detail.task.status] ?? detail.task.status}</p>
                    {detail.task.error_code && <p>실패 코드 {detail.task.error_code}</p>}
                    {detail.task.result_markdown && (
                        <pre style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>
                            {detail.task.result_markdown}
                        </pre>
                    )}
                </>
            )}
        </section>
    )
}