import { useCallback, useEffect, useState } from 'react'

import type { OfficeControls } from '../../engine/world/createOfficeLayout'
import type { OfficeSeatAssignments, OfficeSeatOption, OfficeSeatVisualStatus } from '../../engine/world/officeSeat'


/**
 * React 좌석 배정·선택 및 역할 상태를 현재 Pixi 장면 제어 계약으로 전달
 *
 * @param isConnected 관리자 연결 여부. 미연결 상태에서는 기본 미리보기 배치 사용
 * @param roleStatuses 승인 대기·작업량을 반영한 역할별 시각 상태
 */
export function useOfficeSceneBridge(
    isConnected: boolean,
    roleStatuses: ReadonlyMap<string, OfficeSeatVisualStatus>,
) {
    const [officeControls, setOfficeControls] = useState<OfficeControls | null>(null)
    const [configuredSeats, setConfiguredSeats] = useState<OfficeSeatOption[] | null>(null)
    const [selectedSeatId, setSelectedSeatId] = useState<string | null>(null)

    /** 현재 장면에 좌석 배정을 적용하고 더 이상 배정되지 않은 좌석의 선택 해제 */
    const applySeatAssignments = useCallback((assignments: OfficeSeatAssignments) => {
        if (!officeControls) return
        setConfiguredSeats(officeControls.applySeatAssignments(assignments))
        setSelectedSeatId((current) => assignments.has(current ?? '') ? current : null)
    }, [officeControls])

    /** 연결 해제 시 React에 보관한 조회 좌석 목록 초기화 */
    const resetSeatOptions = useCallback(() => setConfiguredSeats(null), [])

    useEffect(() => {
        if (!isConnected) officeControls?.applySeatAssignments(null)
    }, [isConnected, officeControls])

    useEffect(() => {
        officeControls?.setRoleStatuses(roleStatuses)
    }, [officeControls, roleStatuses])

    useEffect(() => {
        officeControls?.setSelectedSeat(selectedSeatId)
    }, [officeControls, selectedSeatId])

    const seatOptions = configuredSeats ?? officeControls?.seatOptions ?? []
    const selectedSeat = seatOptions.find(({ id }) => id === selectedSeatId)
    const selectedSeatStatus: OfficeSeatVisualStatus = selectedSeat?.roleId
        ? (roleStatuses.get(selectedSeat.roleId) ?? (selectedSeat.isRunning ? 'running' : 'idle'))
        : 'idle'

    return {
        officeControls,
        setOfficeControls,
        // 콜백의 교체는 이전 장면 조회의 정리와 새 장면 재조회에 사용
        onSeatAssignments: officeControls ? applySeatAssignments : null,
        resetSeatOptions,
        seatOptions,
        selectedSeatId,
        setSelectedSeatId,
        selectedSeat,
        selectedSeatStatus,
    }
}
