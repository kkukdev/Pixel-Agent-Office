import { OFFICE_CHARACTER_COUNT, type OfficeSeatAssignment } from '../../engine/world/officeSeat'


export async function loadOfficeSeatAssignments(signal: AbortSignal) {
    const response = await fetch('/api/office/agents', { signal, cache: 'no-store' })

    if (response.status === 401) throw new Error('GitHub 계정을 다시 연결해 주세요.')
    if (response.status === 503) throw new Error('에이전트의 역할과 좌석 설정을 확인해 주세요.')
    if (!response.ok) throw new Error('좌석 설정을 조회하지 못했습니다.')

    const data = await response.json()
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
                || !Number.isInteger(seat.appearance)
                || seat.appearance < 0
                || seat.appearance >= OFFICE_CHARACTER_COUNT
            ) {
                throw new Error('좌석 설정 응답 형식이 올바르지 않습니다.')
            }

            assignments.set(seat.seat_id, {
                roleId: role.role_id,
                roleLabel: role.label,
                appearance: seat.appearance,
            })
        }
    }

    return assignments
}
