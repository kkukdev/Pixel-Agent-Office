/** 스냅샷 QA 상태와 구조화된 판정의 표시 계약 */

export const snapshotQaLabels = {
    waiting_source: '산출물 대기',
    waiting_evidence: '검토 자료 승인 대기',
    reviewing: 'Gemini 검토 중',
    rework_requested: '재작업 승인 대기',
    awaiting_approval: '최종 채택 대기',
    approved: '채택 승인',
    rejected: '사용자 거절',
    exhausted: '재작업 한도 도달',
    failed: '검토를 완료하지 못함',
}

export const snapshotQaVerdicts = { pass: '통과', fail: '수정 필요', insufficient_evidence: '근거 부족' }
export type SnapshotQaDecision = 'approve' | 'reject'

interface SnapshotQaFinding {
    evidence_ref: string
    description: string
}

export interface SnapshotQaStatus {
    status: keyof typeof snapshotQaLabels
    snapshot_sha: string
    source_task_id: string | null
    review_task_id: string | null
    rework_count: number
    max_reworks: number
    result: {
        snapshot_sha: string
        verdict: keyof typeof snapshotQaVerdicts
        summary: string
        findings: SnapshotQaFinding[]
    } | null
}

/** 검토 결과 배열의 근거 식별자와 사용자 표시 문장 검증 */
function isSnapshotQaFinding(value: unknown): value is SnapshotQaFinding {
    if (typeof value !== 'object' || value === null) return false
    const finding = value as Partial<SnapshotQaFinding>
    return typeof finding.evidence_ref === 'string' && typeof finding.description === 'string'
}

/** 공개 QA 상태의 스냅샷·승인 참조·판정 구조 검증 */
export function isSnapshotQaStatus(value: unknown): value is SnapshotQaStatus {
    if (typeof value !== 'object' || value === null) return false
    const qa = value as SnapshotQaStatus
    if (!Object.hasOwn(snapshotQaLabels, qa.status) || typeof qa.snapshot_sha !== 'string'
        || !/^(?:[a-f0-9]{40}|[a-f0-9]{64})$/.test(qa.snapshot_sha)
        || (qa.source_task_id !== null && typeof qa.source_task_id !== 'string')
        || (qa.review_task_id !== null && typeof qa.review_task_id !== 'string')
        || !Number.isSafeInteger(qa.rework_count) || !Number.isSafeInteger(qa.max_reworks)
        || qa.rework_count < 0 || qa.rework_count > qa.max_reworks) return false

    const result = qa.result
    return result === null || (typeof result === 'object' && result.snapshot_sha === qa.snapshot_sha
        && Object.hasOwn(snapshotQaVerdicts, result.verdict) && typeof result.summary === 'string'
        && Array.isArray(result.findings) && result.findings.every(isSnapshotQaFinding))
}
