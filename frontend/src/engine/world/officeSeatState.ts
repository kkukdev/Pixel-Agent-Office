import {
    getRoleWorkingActivity,
    type OfficeCharacterActivity,
    type OfficeSeatAssignments,
    type OfficeSeatVisualStatus,
} from './officeSeat'


export interface OfficeSeatState {
    visualStatus: OfficeSeatVisualStatus
    activity: OfficeCharacterActivity
}


/** 좌석 배정과 역할 상태에서 고정 좌석 순서대로 표시 상태와 착석 동작 계산 */
export function resolveOfficeSeatStates(
    seatIds: Iterable<string>,
    assignments: OfficeSeatAssignments | null,
    roleStatuses: ReadonlyMap<string, OfficeSeatVisualStatus>,
): Map<string, OfficeSeatState> {
    const rolesWithLeasedRunner = new Set<string>()
    for (const assignment of assignments?.values() ?? []) {
        if (assignment.isRunning) rolesWithLeasedRunner.add(assignment.roleId)
    }

    const states = new Map<string, OfficeSeatState>()
    const appliedFallbackRoles = new Set<string>()
    for (const id of seatIds) {
        const assignment = assignments?.get(id)
        let visualStatus: OfficeSeatVisualStatus = 'idle'
        if (assignment?.isRunning) {
            visualStatus = 'running'
        } else if (assignment) {
            const { roleId } = assignment
            const roleStatus = roleStatuses.get(roleId)
            // 임대 좌석의 실행 상태는 우선 표시하고, 역할 보조 상태는 첫 미실행 좌석에만 표시
            const skipDuplicateRunning = roleStatus === 'running' && rolesWithLeasedRunner.has(roleId)
            if (roleStatus && roleStatus !== 'idle' && !skipDuplicateRunning && !appliedFallbackRoles.has(roleId)) {
                appliedFallbackRoles.add(roleId)
                visualStatus = roleStatus
            }
        }
        const activity = assignment && visualStatus === 'running' ? getRoleWorkingActivity(assignment.roleId) : 'idle'
        states.set(id, { visualStatus, activity })
    }
    return states
}
