import { useEffect, useState } from 'react'

import { requestJson } from '../../shared/api/apiClient'
import {
    AWAITING_DECISION_STATUSES,
    QUEUED_TASK_STATUSES,
    RUNNING_TASK_STATUSES,
} from './taskStatusLabels'
import type { TaskSummary } from './taskSummary'


export interface TaskSummaryCounts {
    running: number
    queued: number
    awaitingDecision: number
    awaitingRoles: readonly string[]
}


/**
 * 최근 작업 최대 100건을 조회해 실행 중·대기·승인 대기 건수와 승인 대기 역할 목록을 집계하는 훅
 *
 * @param enabled 조회 활성화 여부(관리자 인증 완료 시 true)
 * @param revision 재조회를 유발하는 이벤트·로컬 리비전 합계
 * @returns 집계된 `TaskSummaryCounts` 또는 비활성·오류 시 null
 */
export function useTaskSummaryCounts(enabled: boolean, revision: number): TaskSummaryCounts | null {
    const [counts, setCounts] = useState<TaskSummaryCounts | null>(null)

    useEffect(() => {
        if (!enabled) return

        const controller = new AbortController()

        async function loadSummary() {
            try {
                const payload = await requestJson<unknown>('/api/tasks?limit=100', {
                    signal: controller.signal,
                    fallbackMessage: '작업 요약 조회 실패',
                })
                if (!Array.isArray(payload)) throw new Error('작업 요약 응답 형식 오류')

                let running = 0
                let queued = 0
                let awaitingDecision = 0
                const awaitingRoleSet = new Set<string>()

                for (const item of payload as TaskSummary[]) {
                    const status = typeof item?.status === 'string' ? item.status : ''
                    if (RUNNING_TASK_STATUSES.has(status)) {
                        running++
                    } else if (AWAITING_DECISION_STATUSES.has(status)) {
                        awaitingDecision++
                        if (typeof item?.role_id === 'string' && item.role_id) {
                            awaitingRoleSet.add(item.role_id)
                        }
                    } else if (QUEUED_TASK_STATUSES.has(status)) {
                        queued++
                    }
                }

                if (!controller.signal.aborted) {
                    setCounts({
                        running,
                        queued,
                        awaitingDecision,
                        awaitingRoles: [...awaitingRoleSet],
                    })
                }
            } catch {
                if (!controller.signal.aborted) {
                    setCounts(null)
                }
            }
        }

        void loadSummary()
        return () => controller.abort()
    }, [enabled, revision])

    return enabled ? counts : null
}
