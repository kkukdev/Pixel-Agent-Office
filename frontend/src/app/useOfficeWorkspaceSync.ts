import { useCallback, useEffect, useMemo, useState } from 'react'

import type { DeveloperSeatStatus, OfficeControls } from '../engine/world/createOfficeLayout'
import type { OfficeSeatOption, OfficeSeatVisualStatus } from '../engine/world/officeSeat'
import { loadOfficeSeatAssignments } from '../features/office/loadOfficeSeatAssignments'
import { useTaskSummaryCounts } from '../features/tasks/useTaskSummaryCounts'
import { getErrorMessage, requestJson } from '../shared/api/apiClient'
import { useTaskEvents } from '../shared/api/useTaskEvents'
import type { DeveloperWorkload } from './WorkspaceView'


/**
 * SSE 이벤트 구독, 좌석 설정 동기화, Developer 작업량 조회 및 오피스 캔버스 상태 반영 훅
 *
 * @param isGitHubConnected 관리자 GitHub 세션 연결 여부
 * @param taskListRevision 로컬 작업 등록 등으로 증가하는 추가 갱신 리비전
 * @returns 오피스 상태, 좌석 선택 상태, 작업 요약 및 재시도·초기화 핸들러
 */
export function useOfficeWorkspaceSync(isGitHubConnected: boolean, taskListRevision: number) {
    const [selectedSeatId, setSelectedSeatId] = useState<string | null>(null)
    const [officeControls, setOfficeControls] = useState<OfficeControls | null>(null)
    const [configuredSeats, setConfiguredSeats] = useState<OfficeSeatOption[] | null>(null)
    const [seatSettingsError, setSeatSettingsError] = useState('')
    const [seatSettingsRetry, setSeatSettingsRetry] = useState(0)
    const [developerWorkload, setDeveloperWorkload] = useState<DeveloperWorkload | null>(null)

    const { connectionStatus, eventRevision } = useTaskEvents(isGitHubConnected)
    const taskSummary = useTaskSummaryCounts(isGitHubConnected, eventRevision + taskListRevision)
    const seatOptions = configuredSeats ?? officeControls?.seatOptions ?? []
    const selectedSeat = seatOptions.find(({ id }) => id === selectedSeatId)

    const resetWorkspaceOnDisconnect = useCallback(() => {
        setConfiguredSeats(null)
        setSeatSettingsError('')
        setDeveloperWorkload(null)
    }, [])

    const retrySeatSettings = useCallback(() => {
        setSeatSettingsError('')
        setSeatSettingsRetry((retry) => retry + 1)
    }, [])

    useEffect(() => {
        if (!officeControls) return

        if (!isGitHubConnected) {
            officeControls.applySeatAssignments(null)
            return
        }

        const controls = officeControls
        const controller = new AbortController()

        async function loadSeatSettings() {
            try {
                const assignments = await loadOfficeSeatAssignments(controller.signal)
                if (controller.signal.aborted) return

                const options = controls.applySeatAssignments(assignments)
                setConfiguredSeats(options)
                setSelectedSeatId((current) => assignments.has(current ?? '') ? current : null)
                setSeatSettingsError('')
            } catch (error) {
                if (controller.signal.aborted) return

                setSeatSettingsError(getErrorMessage(error, '좌석 설정을 조회하지 못했습니다.'))
            }
        }

        void loadSeatSettings()
        return () => controller.abort()
    }, [isGitHubConnected, officeControls, seatSettingsRetry, eventRevision])

    useEffect(() => {
        if (!isGitHubConnected || connectionStatus !== 'connected') {
            return
        }

        const controller = new AbortController()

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

    useEffect(() => {
        officeControls?.setRoleStatuses(roleStatuses)
    }, [officeControls, roleStatuses])

    useEffect(() => {
        officeControls?.setSelectedSeat(selectedSeatId)
    }, [officeControls, selectedSeatId])

    const selectedSeatStatus: OfficeSeatVisualStatus = selectedSeat?.roleId
        ? (roleStatuses.get(selectedSeat.roleId) ?? (selectedSeat.isRunning ? 'running' : 'idle'))
        : 'idle'

    return {
        connectionStatus,
        eventRevision,
        taskSummary,
        officeControls,
        setOfficeControls,
        seatOptions,
        selectedSeatId,
        setSelectedSeatId,
        selectedSeat,
        selectedSeatStatus,
        seatSettingsError,
        retrySeatSettings,
        developerStatus,
        liveDeveloperWorkload,
        resetWorkspaceOnDisconnect,
    }
}
