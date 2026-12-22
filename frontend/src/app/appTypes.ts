/** 애플리케이션 셸 내비게이션 및 워크스페이스 조합에서 공유하는 공통 타입 정의 */

export type AppSection = 'workspace' | 'schedules' | 'models'

export type MobileNavTab = 'office' | 'tasks' | 'schedules' | 'models'

export type MobileView = 'office' | 'dashboard'

export interface DeveloperWorkload {
    queued: number
    running: number
}
