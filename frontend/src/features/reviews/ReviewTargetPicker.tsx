import { useState } from 'react'

import { getErrorMessage, requestJson } from '../../shared/api/apiClient'
import { useApiList } from '../../shared/api/useApiList'
import { classifyClientError, logClientEvent } from '../../shared/log/clientLog'
import { AlertBanner, Button } from '../../shared/ui'
import { PermissionModeSelector, type PermissionMode } from '../tasks/PermissionModeSelector'
import { useWebSearchDefaults, type WebSearchMode } from '../tasks/webSearchMode'
import { WebSearchModeSelector } from '../tasks/WebSearchModeSelector'
import './ReviewTargetPicker.css'


type Project = { project_id: string }
type PullRequest = { number: number; title: string }
type RegisteredReview = { taskId: string; projectId: string; pullNumber: number }


/**
 * 선택된 프로젝트의 열린 PR 목록을 조회해 드롭다운으로 제공하는 하위 선택기
 *
 * @param props 프로젝트 ID, 현재 선택된 PR 번호, 변경 콜백 및 제출 중 여부
 * @returns PR 선택 드롭다운 및 상태 안내 요소
 */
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
                <p role="status" className="review-picker-status">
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


/**
 * 허용된 프로젝트와 열린 PR, 권한 모드를 선택해 수동 PR 리뷰 작업을 등록하는 폼
 *
 * @param props 리뷰 등록 완료 시 작업 ID를 전달하는 콜백
 * @returns PR 리뷰 요청 폼 JSX 요소
 */
export function ReviewTargetPicker({
    onReviewRegistered,
}: {
    onReviewRegistered: (taskId: string) => void
}) {
    const state = useApiList<Project>('/api/projects')

    const [projectId, setProjectId] = useState('')
    const [pullNumber, setPullNumber] = useState('')
    const [permissionMode, setPermissionMode] = useState<PermissionMode>('B')
    const [webSearchOverride, setWebSearchOverride] = useState<WebSearchMode | null>(null)
    const [isSubmitting, setIsSubmitting] = useState(false)
    const [lastRegistered, setLastRegistered] = useState<RegisteredReview | null>(null)
    const [submitError, setSubmitError] = useState('')
    const searchDefaults = useWebSearchDefaults()
    const roleDefaultSearchMode = searchDefaults.defaultForRole('developer')
    const webSearchMode = webSearchOverride ?? roleDefaultSearchMode

    const projects = state.status === 'ready' ? state.items : []

    function changePull(value: string) {
        setPullNumber(value)
        setPermissionMode('B')
        setWebSearchOverride(null)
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
            const result = await requestJson<{ task_id?: unknown }>(
                `/api/projects/${encodeURIComponent(projectId)}/reviews`,
                {
                    method: 'POST',
                    action: 'review-create',
                    jsonBody: {
                        pull_number: number,
                        permission_mode: permissionMode,
                        web_search_mode: webSearchMode,
                    },
                    expectedStatus: 202,
                    fallbackMessage: '리뷰 요청을 등록하지 못했습니다.',
                    statusMessages: {
                        401: 'GitHub 계정을 다시 연결해 주세요.',
                        404: '리뷰할 프로젝트 또는 PR을 찾을 수 없습니다.',
                    },
                },
            )
            if (typeof result?.task_id !== 'string' || !result.task_id) {
                throw new Error('접수된 작업 ID를 확인할 수 없습니다.')
            }

            setLastRegistered({ taskId: result.task_id, projectId, pullNumber: number })
            setPullNumber('')
            setPermissionMode('B')
            setWebSearchOverride(null)
            logClientEvent('review_request_submitted', {
                area: 'reviews',
                projectId,
                pullNumber: number,
                taskId: result.task_id,
                status: 'queued',
            })
            onReviewRegistered(result.task_id)
        } catch (error) {
            logClientEvent(
                'review_request_failed',
                {
                    area: 'reviews',
                    projectId,
                    pullNumber: number,
                    errorCode: classifyClientError(error),
                },
                'warn',
            )
            setSubmitError(getErrorMessage(error, '리뷰 요청을 등록하지 못했습니다.'))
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
                    <p role="status" className="review-picker-status">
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

            <WebSearchModeSelector
                value={webSearchMode}
                onChange={setWebSearchOverride}
                roleDefault={roleDefaultSearchMode}
                hasConfiguredProvider={searchDefaults.hasConfiguredProvider}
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
