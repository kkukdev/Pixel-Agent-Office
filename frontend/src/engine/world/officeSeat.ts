/* 15석 오피스 좌석 식별자·상태 타입 및 12종 캐릭터 외형 규격 정의 */

import type { Container, Graphics, Sprite } from 'pixi.js'


export const OFFICE_UPPER_CENTER_SEAT_ID = 'office-upper-top-center'
export const OFFICE_CHARACTER_COUNT = 12


export type OfficeFacing = 'up' | 'down' | 'left' | 'right'
export type OfficeCharacterActivity = 'idle' | 'typing' | 'reading'
export type OfficeSeatVisualStatus = 'idle' | 'queued' | 'running' | 'waiting_approval' | 'failed'

export interface OfficeSeatOption {
    id: string
    label: string
    seatLabel: string
    roleId: string | null
    roleLabel: string | null
    appearance: number
    isRunning: boolean
}

export interface OfficeSeatHover {
    seatId: string
    seatLabel: string
    roleId: string | null
    roleLabel: string | null
    status: OfficeSeatVisualStatus
    xRatio: number
    yRatio: number
}

export interface OfficeSeatAssignment {
    roleId: string
    roleLabel: string
    appearance: number
    isRunning: boolean
}

export type OfficeSeatAssignments = ReadonlyMap<string, OfficeSeatAssignment>


export interface OfficeSeat {
    id: string
    label: string
    facing: OfficeFacing
    occupantLayer: Container
    pcSprite: Sprite
    screenGlow: Graphics | null
}


const READING_ROLES = new Set(['researcher', 'planner', 'qa'])


/**
 * 에이전트 역할 ID에 대응하는 실행 중 착석 애니메이션 활동 유형 반환
 * `researcher`·`planner`·`qa`는 문서 읽기(`reading`), 그 외 역할은 타이핑(`typing`) 적용
 *
 * @param roleId 에이전트 역할 식별자
 * @returns 실행 중 적용할 캐릭터 활동 유형
 */
export function getRoleWorkingActivity(roleId: string | null | undefined): OfficeCharacterActivity {
    if (!roleId) return 'typing'
    return READING_ROLES.has(roleId) ? 'reading' : 'typing'
}
