import { useState } from 'react'

import { useApiList } from '../../shared/api/useApiList'
import { AlertBanner, Button } from '../../shared/ui'
import { PermissionModeSelector, type PermissionMode } from '../tasks/PermissionModeSelector'


type Project = { project_id: string }
type PullRequest = { number: number; title: string }
type RegisteredReview = { taskId: string; projectId: string; pullNumber: number }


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
    const pullsUrl = projectId ? `/api/projects/${encodeURIComponent(projectId)}/pulls` : null
    const state = useApiList<PullRequest>(pullsUrl)
    const pulls = state.status === 'ready' ? state.items : []
    const placeholder = !projectId
        ? '먼저 프로젝트를 선택해 주세요'
        : state.status === 'loading'
            ? '열린 PR을 불러오는 중입니다…'
            : state.status === 'ready' && pulls.length === 0
                ? '열린 PR이 없습니다'
                : 'PR을 선택해 주세요'

    return (
        <div>
            <label htmlFor="review-pull">PR 선택</label>
            <select
                id="review-pull"
                name="pull_number"
                value={pullNumber}
                onChange={(event) => onPullChange(event.target.value)}
                disabled={!projectId || pulls.length === 0 || isSubmitting}
            >
                <option value="">{placeholder}</option>
                {pulls.map(({ number, title }) => (
                    <option key={number} value={number}>{`#${number} ${title}`}</option>
                ))}
            </select>

            {state.status === 'loading' && (
                <p role="status" style={{ marginTop: '0.375rem', fontSize: 'var(--text-xs)' }}>
                    열린 PR을 불러오는 중입니다…
                </p>
            )}
            {state.status === 'error' && (
                <AlertBanner tone="danger" compact>{state.message}</AlertBanner>
            )}
            {state.status === 'ready' && pulls.length === 0 && (
                <AlertBanner tone="info" compact>열린 PR이 없습니다.</AlertBanner>
            )}
        </div>
    )
}


export function ReviewTargetPicker({
    onReviewRegistered,
}: {
    onReviewRegistered: (taskId: string) => void
}) {
    const state = useApiList<Project>('/api/projects')

    const [projectId, setProjectId] = useState('')
    const [pullNumber, setPullNumber] = useState('')
    const [permissionMode, setPermissionMode] = useState<PermissionMode>('B')
    const [isSubmitting, setIsSubmitting] = useState(false)
    const [lastRegistered, setLastRegistered] = useState<RegisteredReview | null>(null)
    const [submitError, setSubmitError] = useState('')

    const projects = state.status === 'ready' ? state.items : []

    function changePull(value: string) {
        setPullNumber(value)
        setPermissionMode('B')
        setSubmitError('')
    }

    /** 선택한 PR을 대기 작업으로 등록하고 연속 접수가 가능하도록 입력 상태를 정리 */
    async function submitReview() {
        const number = Number(pullNumber)
        if (!projectId || !Number.isSafeInteger(number) || number < 1 || isSubmitting) {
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
                    body: JSON.stringify({ pull_number: number, permission_mode: permissionMode }),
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

            setLastRegistered({ taskId: result.task_id, projectId, pullNumber: number })
            setPullNumber('')
            setPermissionMode('B')
            onReviewRegistered(result.task_id)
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
                    id="review-project"
                    value={projectId}
                    disabled={projects.length === 0 || isSubmitting}
                    onChange={(event) => {
                        setProjectId(event.target.value)
                        changePull('')
                    }}
                >
                    <option value="">프로젝트를 선택해 주세요</option>
                    {projects.map(({ project_id }) => (
                        <option key={project_id} value={project_id}>{project_id}</option>
                    ))}
                </select>

                {state.status === 'loading' && (
                    <p role="status" style={{ marginTop: '0.375rem', fontSize: 'var(--text-xs)' }}>
                        프로젝트를 불러오는 중입니다…
                    </p>
                )}
                {state.status === 'error' && (
                    <AlertBanner tone="danger" compact>{state.message}</AlertBanner>
                )}
                {state.status === 'ready' && projects.length === 0 && (
                    <AlertBanner tone="info" compact>등록된 허용 프로젝트가 없습니다.</AlertBanner>
                )}
            </div>

            <PullRequestPicker
                projectId={projectId}
                pullNumber={pullNumber}
                onPullChange={changePull}
                isSubmitting={isSubmitting}
            />

            <PermissionModeSelector
                value={permissionMode}
                onChange={setPermissionMode}
                disabled={!projectId || !pullNumber || isSubmitting}
            />

            <Button
                variant="primary"
                fullWidth
                isLoading={isSubmitting}
                disabled={!projectId || !pullNumber}
                onClick={() => void submitReview()}
            >
                {isSubmitting ? '등록 중…' : 'PR 리뷰 요청'}
            </Button>

            {lastRegistered && (
                <AlertBanner
                    tone="success"
                    compact
                    action={
                        <Button
                            variant="secondary"
                            size="sm"
                            onClick={() => onReviewRegistered(lastRegistered.taskId)}
                        >
                            상세 보기
                        </Button>
                    }
                >
                    {lastRegistered.projectId} #{lastRegistered.pullNumber} 리뷰가 접수되었습니다. 다른 PR을 이어서 선택할 수 있습니다.
                </AlertBanner>
            )}

            {submitError && (
                <AlertBanner tone="danger" compact>{submitError}</AlertBanner>
            )}
        </div>
    )
}
