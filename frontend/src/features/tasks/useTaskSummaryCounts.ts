import { useEffect, useState } from 'react'

import type { TaskSummary } from './taskSummary'


export interface TaskSummaryCounts {
    running: number
    queued: number
    awaitingDecision: number
    awaitingRoles: readonly string[]
}

const RUNNING_STATUSES = new Set(['running', 'planning'])
const QUEUED_STATUSES = new Set([
    'queued',
    'waiting_children',
    'waiting_dependencies',
    'waiting_retry',
])
const APPROVAL_STATUSES = new Set([
    'waiting_approval',
    'waiting_change_approval',
    'waiting_change_decision',
])


export function useTaskSummaryCounts(enabled: boolean, revision: number): TaskSummaryCounts | null {
    const [counts, setCounts] = useState<TaskSummaryCounts | null>(null)

    useEffect(() => {
        if (!enabled) return

        const controller = new AbortController()

        async function loadSummary() {
            try {
                const response = await fetch('/api/tasks?limit=100', {
                    signal: controller.signal,
                    cache: 'no-store',
                })
                if (!response.ok) throw new Error('작업 요약 조회 실패')

                const payload: unknown = await response.json()
                if (!Array.isArray(payload)) throw new Error('작업 요약 응답 형식 오류')

                let running = 0
                let queued = 0
                let awaitingDecision = 0
                const awaitingRoleSet = new Set<string>()

                for (const item of payload as TaskSummary[]) {
                    const status = typeof item?.status === 'string' ? item.status : ''
                    if (RUNNING_STATUSES.has(status)) {
                        running++
                    } else if (APPROVAL_STATUSES.has(status)) {
                        awaitingDecision++
                        if (typeof item?.role_id === 'string' && item.role_id) {
                            awaitingRoleSet.add(item.role_id)
                        }
                    } else if (QUEUED_STATUSES.has(status)) {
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
