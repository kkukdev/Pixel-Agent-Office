import { useCallback, useEffect, useMemo, useState } from 'react'

import type { DeveloperSeatStatus } from '../engine/world/createOfficeLayout'
import type { OfficeSeatVisualStatus } from '../engine/world/officeSeat'
import { useOfficeSceneBridge, useOfficeSeatSettings } from '../features/office'
import { useTaskSummaryCounts } from '../features/tasks'
import { requestJson } from '../shared/api/apiClient'
import { useTaskEvents } from '../shared/api/useTaskEvents'
import type { DeveloperWorkload } from './appTypes'


/**
 * SSE 갱신과 작업량 조회를 좌석 설정 및 오피스 장면 연결에 조합하는 훅
 *
 * @param isGitHubConnected 관리자 GitHub 세션 연결 여부
 * @param taskListRevision 로컬 작업 등록 등으로 증가하는 추가 갱신 리비전
 * @returns 오피스 상태, 좌석 선택 상태, 작업 요약 및 재시도·초기화 핸들러
 */
export function useOfficeWorkspaceSync(isGitHubConnected: boolean, taskListRevision: number) {
    const [developerWorkload, setDeveloperWorkload] = useState<DeveloperWorkload | null>(null)

    const { connectionStatus, eventRevision } = useTaskEvents(isGitHubConnected)
    const taskSummary = useTaskSummaryCounts(isGitHubConnected, eventRevision + taskListRevision)

    useEffect(() => {
        if (!isGitHubConnected || connectionStatus !== 'connected') {
            return
        }

        const controller = new AbortController()

        /** 현재 SSE 리비전의 Developer 작업량 조회 및 형식 검증 */
        async function loadDeveloperStatus() {
            try {
                const workload = await requestJson<DeveloperWorkload>('/api/office/developer-status', {
                    signal: controller.signal,
                    fallbackMessage: 'Developer 상태 조회 실패',
                })
                if (
                    !workload
                    || !Number.isSafeInteger(workload.queued)
                    || !Number.isSafeInteger(workload.running)
                    || workload.queued < 0
                    || workload.running < 0
                ) {
                    throw new Error('Developer 상태 응답 형식 오류')
                }

                if (!controller.signal.aborted) setDeveloperWorkload(workload)
            } catch {
                if (!controller.signal.aborted) setDeveloperWorkload(null)
            }
        }

        void loadDeveloperStatus()
        return () => controller.abort()
    }, [isGitHubConnected, connectionStatus, eventRevision])

    const liveDeveloperWorkload = isGitHubConnected && connectionStatus === 'connected'
        ? developerWorkload
        : null

    let developerStatus: DeveloperSeatStatus = 'unknown'
    if (liveDeveloperWorkload) {
        if (liveDeveloperWorkload.running > 0) developerStatus = 'running'
        else if (liveDeveloperWorkload.queued > 0) developerStatus = 'queued'
        else developerStatus = 'idle'
    }

    const roleStatuses = useMemo(() => {
        const statuses = new Map<string, OfficeSeatVisualStatus>()
        if (isGitHubConnected && connectionStatus === 'connected') {
            if (developerStatus === 'running') {
                statuses.set('developer', 'running')
            } else if (developerStatus === 'queued') {
                statuses.set('developer', 'queued')
            }

            for (const roleId of taskSummary?.awaitingRoles ?? []) {
                statuses.set(roleId, 'waiting_approval')
            }
        }
        return statuses
    }, [isGitHubConnected, connectionStatus, developerStatus, taskSummary])

    const { onSeatAssignments, resetSeatOptions, ...scene } = useOfficeSceneBridge(isGitHubConnected, roleStatuses)
    const { seatSettingsError, resetSeatSettings, retrySeatSettings } = useOfficeSeatSettings(
        isGitHubConnected, eventRevision, onSeatAssignments,
    )

    /** 관리자 연결 해제 시 이전 세션의 좌석 조회와 화면 상태 초기화 */
    const resetWorkspaceOnDisconnect = useCallback(() => {
        resetSeatSettings()
        resetSeatOptions()
        setDeveloperWorkload(null)
    }, [resetSeatSettings, resetSeatOptions])

    return {
        connectionStatus,
        eventRevision,
        taskSummary,
        ...scene,
        seatSettingsError,
        retrySeatSettings,
        developerStatus,
        liveDeveloperWorkload,
        resetWorkspaceOnDisconnect,
    }
}
