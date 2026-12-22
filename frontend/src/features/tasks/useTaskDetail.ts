import { useEffect, useState } from 'react'

import { getErrorMessage } from '../../shared/api/apiClient'
import type { ReviewDecisionFeedback } from '../reviews/ReviewDecisionCard'
import type { ReviewPublicationInfo, TaskDetail, TaskFeedback } from './taskDetailValidation'
import { readTaskDetail } from './tasksApi'


export type TaskDetailState =
    | { status: 'loading' }
    | { status: 'ready'; task: TaskDetail }
    | { status: 'error'; message: string }


/**
 * 작업 상세 데이터 조회, 수동·SSE 재조회, 우선순위·의사결정·리뷰 게시 후 상태 동기화 훅
 *
 * @param taskId 조회할 작업 ID
 * @param eventRevision SSE 이벤트 수신으로 증가하는 갱신 리비전
 * @returns 작업 상세 상태, 피드백 및 갱신 핸들러
 */
export function useTaskDetail(taskId: string, eventRevision: number) {
    const [detail, setDetail] = useState<TaskDetailState>({ status: 'loading' })
    const [refreshCount, setRefreshCount] = useState(0)
    const [isSavingPriority, setIsSavingPriority] = useState(false)
    const [priorityFeedback, setPriorityFeedback] = useState<TaskFeedback | null>(null)
    const [decisionFeedback, setDecisionFeedback] = useState<ReviewDecisionFeedback | null>(null)

    useEffect(() => {
        const controller = new AbortController()

        async function loadTask() {
            try {
                const task = await readTaskDetail(taskId, controller.signal)
                if (!controller.signal.aborted) {
                    setDetail({ status: 'ready', task })
                }
            } catch (error) {
                if (!controller.signal.aborted) {
                    setDetail({
                        status: 'error',
                        message: getErrorMessage(error, '작업 상태를 불러오지 못했습니다.'),
                    })
                }
            }
        }

        void loadTask()
        return () => controller.abort()
    }, [taskId, refreshCount, eventRevision])

    /** 작업 상세를 로딩 상태로 되돌리고 서버에서 최신 스냅샷 재조회 */
    function refreshTask() {
        setDetail({ status: 'loading' })
        setRefreshCount((count) => count + 1)
    }

    /** 권한·변경안 결정 처리 후 피드백 표시 및 작업 상세 재조회 */
    function refreshAfterDecision(feedback: ReviewDecisionFeedback) {
        setDecisionFeedback(feedback)
        refreshTask()
    }

    /** 수동 리뷰 게시 완료 결과를 현재 작업 상세 스냅샷에 즉시 반영 */
    function updateReviewPublication(published: ReviewPublicationInfo) {
        setDetail((current) => current.status === 'ready'
            ? { ...current, task: { ...current.task, review_publication: published } }
            : current)
    }

    return {
        detail,
        refreshCount,
        isSavingPriority,
        setIsSavingPriority,
        priorityFeedback,
        setPriorityFeedback,
        decisionFeedback,
        refreshTask,
        refreshAfterDecision,
        updateReviewPublication,
    }
}
