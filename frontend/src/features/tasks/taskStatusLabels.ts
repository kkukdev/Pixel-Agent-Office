export const statusLabels: Record<string, string> = {
    queued: '대기 중',
    running: '실행 중',
    waiting_approval: '승인 대기',
    waiting_change_approval: '변경안 승인 대기',
    waiting_change_decision: '후속 선택 대기',
    planning: '계획 대기',
    waiting_children: '하위 작업 대기',
    waiting_dependencies: '선행 작업 대기',
    blocked: '차단됨',
    cancelled: '취소됨',
    completed: '완료',
    failed: '실패',
}
