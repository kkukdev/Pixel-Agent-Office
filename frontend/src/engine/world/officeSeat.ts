import type { Container } from 'pixi.js'


export const OFFICE_UPPER_CENTER_SEAT_ID = 'office-upper-top-center'
export const OFFICE_CHARACTER_COUNT = 12


export type OfficeFacing = 'up' | 'down' | 'left' | 'right'
export type OfficeCharacterActivity = 'idle' | 'typing' | 'reading'

export type OfficeSeatOption = Pick<OfficeSeat, 'id' | 'label'> & { roleId: string | null }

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
}


const READING_ROLES = new Set(['researcher', 'planner', 'qa'])


export function getRoleWorkingActivity(roleId: string | null | undefined): OfficeCharacterActivity {
  if (!roleId) return 'typing'
  return READING_ROLES.has(roleId) ? 'reading' : 'typing'
}
