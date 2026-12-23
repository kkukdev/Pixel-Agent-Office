import { useCallback, useEffect, useRef, useState } from 'react'

import type { OfficeSeatAssignments } from '../../engine/world/officeSeat'
import { getErrorMessage } from '../../shared/api/apiClient'
import { loadOfficeSeatAssignments } from './loadOfficeSeatAssignments'


/**
 * 인증된 오피스의 좌석 조회·오류·재시도를 관리하고 최신 결과만 전달
 *
 * @param isConnected 관리자 GitHub 세션 연결 여부
 * @param eventRevision SSE 최초 연결·재연결·작업 변경에 따른 갱신 리비전
 * @param onAssignments 장면에 연결된 결과 소비자. null이면 장면 준비 전으로 조회 보류
 */
export function useOfficeSeatSettings(
    isConnected: boolean,
    eventRevision: number,
    onAssignments: ((assignments: OfficeSeatAssignments) => void) | null,
) {
    const [seatSettingsError, setSeatSettingsError] = useState('')
    const [retryRevision, setRetryRevision] = useState(0)
    const activeRequest = useRef<AbortController | null>(null)

    /** 연결 해제·재시도 시 다음 렌더링 전에 이전 결과 무효화 */
    const resetSeatSettings = useCallback(() => {
        activeRequest.current?.abort()
        setSeatSettingsError('')
    }, [])

    /** 좌석 조회 오류를 지우고 같은 SSE 리비전에서도 재조회 */
    const retrySeatSettings = useCallback(() => {
        resetSeatSettings()
        setRetryRevision((revision) => revision + 1)
    }, [resetSeatSettings])

    useEffect(() => {
        if (!isConnected || !onAssignments) return

        const controller = new AbortController()
        activeRequest.current = controller
        const acceptAssignments = onAssignments

        /** 유효한 조회 결과를 현재 장면의 소비자에 전달 */
        async function loadSeatSettings() {
            try {
                const assignments = await loadOfficeSeatAssignments(controller.signal)
                if (controller.signal.aborted) return

                acceptAssignments(assignments)
                setSeatSettingsError('')
            } catch (error) {
                if (!controller.signal.aborted) {
                    setSeatSettingsError(getErrorMessage(error, '좌석 설정을 조회하지 못했습니다.'))
                }
            }
        }

        void loadSeatSettings()
        return () => {
            // 새 장면·리비전이나 연결 해제 이후에는 기존 응답을 전달하지 않음
            controller.abort()
            activeRequest.current = null
        }
    }, [isConnected, eventRevision, onAssignments, retryRevision])

    return { seatSettingsError, resetSeatSettings, retrySeatSettings }
}
