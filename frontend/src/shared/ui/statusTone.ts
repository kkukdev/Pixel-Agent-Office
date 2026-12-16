export type BadgeTone = 'neutral' | 'brand' | 'creative' | 'success' | 'warning' | 'danger'


/**
 * 백엔드 작업 상태 코드를 공통 UI 배지 톤으로 매핑
 *
 * @param status 작업 상태 문자열
 * @returns 상태에 대응하는 `BadgeTone` 값
 */
export function getTaskStatusTone(status: string): BadgeTone {
    switch (status) {
        case 'running':
        case 'completed':
            return 'success'
        case 'queued':
        case 'waiting_approval':
        case 'waiting_change_approval':
        case 'waiting_change_decision':
        case 'waiting_retry':
            return 'warning'
        case 'failed':
        case 'blocked':
            return 'danger'
        case 'planning':
        case 'waiting_children':
        case 'waiting_dependencies':
            return 'creative'
        default:
            return 'neutral'
    }
}
