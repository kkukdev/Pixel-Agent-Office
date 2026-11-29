import { useEffect, useState } from 'react'

import { ReviewTaskDetail } from './ReviewTaskDetail'


type Project = { project_id: string }
type PullRequest = { number: number; title: string }

type ListState<T> =
  | { status: 'loading' }
  | { status: 'ready'; items: T[] }
  | { status: 'error'; message: string }


/** 컴포넌트가 사라지면 사용 중인 목록 요청을 취소 */
function useApiList<T>(url: string): ListState<T> {
    const [state, setState] = useState<ListState<T>>({ status: 'loading' })

    useEffect(() => {
        const controller = new AbortController()

        async function load() {
            try {
                const response = await fetch(url, { signal: controller.signal })

                if (response.status === 401) {
                    throw new Error('관리자 로그인이 필요합니다.')
                }
                if (response.status === 403) {
                    throw new Error('관리자 권한이 필요합니다.')
                }
                if (!response.ok) {
                    throw new Error('목록을 불러오지 못했습니다.')
                }

                const items: unknown = await response.json()
                if (!Array.isArray(items)) {
                    throw new Error('목록 응답 형식이 올바르지 않습니다.')
                }

                if (!controller.signal.aborted) {
                    setState({
                        status: 'ready',
                        items: items as T[],
                    })
                }
            } catch (error) {
                if (!controller.signal.aborted) {
                    setState({
                        status: 'error',
                        message: error instanceof Error ? error.message : '목록을 불러오지 못했습니다.',
                    })
                }
            }
        }

        void load()

        return () => controller.abort()
    }, [url])

    return state
}


function PullRequestPicker({
    projectId,
    pullNumber,
    onPullChange,
    isSubmitting,
}: {
    projectId: string
    pullNumber: string
    onPullChange: (value: string) => void
    isSubmitting: boolean
}) {
    const state = useApiList<PullRequest>(
        `/api/projects/${encodeURIComponent(projectId)}/pulls`,
    )
    const pulls = state.status === 'ready' ? state.items : []


    return (
        <div>
            <label htmlFor="review-pull">PR 선택</label>
            <select
                id="review-pull"
                name="pull_number"
                value={pullNumber}
                onChange={(event) => onPullChange(event.target.value)}
                disabled={pulls.length === 0 || isSubmitting}
            >
                <option value="">PR을 선택해 주세요</option>
                {pulls.map(({ number, title}) => (
                    <option key={number} value={number}>{`#${number} ${title}`}</option>
                ))}
            </select>

            {state.status === 'loading' && <p role="status">PR을 불러오는 중입니다.</p>}
            {state.status === 'error' && <p role="alert">{state.message}</p>}
            {state.status === 'ready' && pulls.length === 0 && (
                <p role="status">열린 PR이 없습니다.</p>
            )}
        </div>
    )
}


export function ReviewTargetPicker() {
    const state = useApiList<Project>('/api/projects')

    const [projectId, setProjectId] = useState('')
    const [pullNumber, setPullNumber] = useState('')
    const [isSubmitting, setIsSubmitting] = useState(false)
    const [taskId, setTaskId] = useState('')
    const [submitError, setSubmitError] = useState('')

    const projects = state.status === 'ready' ? state.items : []

    function changePull(value: string) {
        setPullNumber(value)
        setTaskId('')
        setSubmitError('')
    }

    /** 선택한 PR을 대기 작업으로 등록하고 접수된 작업 ID를 표시 */
    async function submitReview() {
        const number = Number(pullNumber)
        if (!projectId || !Number.isSafeInteger(number) || number < 1 || isSubmitting || taskId) {
            return
        }

        setIsSubmitting(true)
        setSubmitError('')

        try {
            const response = await fetch(
                `/api/projects/${encodeURIComponent(projectId)}/reviews`,
                {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json',
                        'X-Office-Action': 'review-create',
                    },
                    body: JSON.stringify({ pull_number: number }),
                },
            )

            if (response.status === 401) {
                throw new Error('GitHub 계정을 다시 연결해 주세요.')
            }
            if (response.status === 404) {
                throw new Error('리뷰할 프로젝트 또는 PR을 찾을 수 없습니다.')
            }
            if (response.status !== 202) {
                throw new Error('리뷰 요청을 등록하지 못했습니다.')
            }

            const result = await response.json()
            if (typeof result?.task_id !== 'string' || !result.task_id) {
                throw new Error('접수된 작업 ID를 확인할 수 없습니다.')
            }

            setTaskId(result.task_id)
        } catch (error) {
            setSubmitError(
                error instanceof Error ? error.message : '리뷰 요청을 등록하지 못했습니다.',
            )
        } finally {
            setIsSubmitting(false)
        }
    }


    return (
        <div className="review-target-picker">
            <div>
                <label htmlFor="review-project">리뷰 프로젝트</label>
                <select
                    id="review-project" value={projectId}
                    disabled={projects.length === 0 || isSubmitting}
                    onChange={(event) => {
                        setProjectId(event.target.value)
                        changePull('')
                    }}
                >
                    <option value="">프로젝트를 선택해 주세요.</option>
                    {projects.map(({ project_id }) => (
                        <option key={project_id} value={project_id}>{project_id}</option>
                    ))}
                </select>
                {state.status === 'loading' && <p role="status">프로젝트를 불러오는 중입니다.</p>}
                {state.status === 'error' && <p role="alert">{state.message}</p>}
                {state.status === 'ready' && projects.length === 0 && (
                    <p role="status">등록된 프로젝트가 없습니다.</p>
                )}
            </div>
            {projectId && (
                <PullRequestPicker
                    key={projectId}
                    projectId={projectId}
                    pullNumber={pullNumber}
                    onPullChange={changePull}
                    isSubmitting={isSubmitting}
                />
            )}

            {projectId && (
                <button
                    type="button"
                    disabled={!pullNumber || isSubmitting || Boolean(taskId)}
                    onClick={() => void submitReview()}
                >
                    {isSubmitting ? '등록 중…' : '리뷰 요청'}
                </button>
            )}

            {taskId && (
                <>
                    <p role="status">리뷰 요청이 접수되었습니다.</p>
                    <ReviewTaskDetail key={taskId} taskId={taskId} />
                </>
            )}
            {submitError && <p role="alert">{submitError}</p>}
        </div>
    )
}