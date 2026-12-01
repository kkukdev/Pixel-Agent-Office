import type { Container } from 'pixi.js'


export const OFFICE_UPPER_CENTER_SEAT_ID = 'office-upper-top-center'


export type OfficeFacing = 'up' | 'down' | 'left' | 'right'

export type OfficeSeatOption = Pick<OfficeSeat, 'id' | 'label'>


export interface OfficeSeat {
    id: string
    label: string
    facing: OfficeFacing
    occupantLayer: Container
}
