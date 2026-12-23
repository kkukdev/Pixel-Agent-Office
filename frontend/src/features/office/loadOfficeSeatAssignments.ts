import { OFFICE_CHARACTER_COUNT, type OfficeSeatAssignment, type OfficeSeatAssignments } from '../../engine/world/officeSeat'
import { requestJson } from '../../shared/api/apiClient'


function isValidAppearance(appearance: unknown): appearance is number {
    return typeof appearance === 'number'
        && Number.isInteger(appearance)
        && appearance >= 0
        && appearance < OFFICE_CHARACTER_COUNT
}


/**
 * `/api/office/agents`에서 역할별 좌석 배치와 현재 임대 실행 중인 좌석 정보를 조회·검증해 맵으로 변환
 *
 * @param signal 요청 취소용 AbortSignal
 * @returns 좌석 ID를 키로 하는 `OfficeSeatAssignment` 맵
 */
export async function loadOfficeSeatAssignments(signal: AbortSignal): Promise<OfficeSeatAssignments> {
    const data = await requestJson<{ roles?: unknown; leased_seats?: unknown }>('/api/office/agents', {
        signal,
        fallbackMessage: '좌석 설정을 조회하지 못했습니다.',
        statusMessages: {
            401: 'GitHub 계정을 다시 연결해 주세요.',
            503: '에이전트의 역할과 좌석 설정을 확인해 주세요.',
        },
    })
    if (!Array.isArray(data?.roles)) throw new Error('좌석 설정 응답 형식이 올바르지 않습니다.')

    const assignments = new Map<string, OfficeSeatAssignment>()

    for (const role of data.roles) {
        if (
            typeof role?.role_id !== 'string'
            || !role.role_id
            || typeof role.label !== 'string'
            || !role.label.trim()
            || !Array.isArray(role.seats)
        ) {
            throw new Error('좌석 설정 응답 형식이 올바르지 않습니다.')
        }

        for (const seat of role.seats) {
            if (
                typeof seat?.seat_id !== 'string'
                || !seat.seat_id
                || assignments.has(seat.seat_id)
                || !isValidAppearance(seat.appearance)
            ) {
                throw new Error('좌석 설정 응답 형식이 올바르지 않습니다.')
            }

            assignments.set(seat.seat_id, {
                roleId: role.role_id,
                roleLabel: role.label,
                appearance: seat.appearance,
                isRunning: false,
            })
        }
    }

    // 실행 중인 좌석에는 임대가 끝날 때까지 점유 당시 역할과 외형을 표시
    const leasedSeats = data.leased_seats ?? []
    if (!Array.isArray(leasedSeats)) throw new Error('실행 중인 좌석 응답 형식이 올바르지 않습니다.')

    const leasedSeatIds = new Set<string>()
    for (const seat of leasedSeats) {
        if (
            typeof seat?.seat_id !== 'string'
            || !seat.seat_id
            || leasedSeatIds.has(seat.seat_id)
            || typeof seat.role_id !== 'string'
            || !seat.role_id
            || typeof seat.role_label !== 'string'
            || !seat.role_label.trim()
            || !isValidAppearance(seat.appearance)
        ) {
            throw new Error('실행 중인 좌석 응답 형식이 올바르지 않습니다.')
        }
        leasedSeatIds.add(seat.seat_id)
        assignments.set(seat.seat_id, {
            roleId: seat.role_id,
            roleLabel: seat.role_label,
            appearance: seat.appearance,
            isRunning: true,
        })
    }

    return assignments
}
