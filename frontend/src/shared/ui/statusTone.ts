export type BadgeTone = 'neutral' | 'brand' | 'creative' | 'success' | 'warning' | 'danger'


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
