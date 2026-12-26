import { useEffect, useRef, useState } from 'react'

import { getErrorMessage } from '../../shared/api/apiClient'
import { Badge, Button, ConfirmDialog, Panel } from '../../shared/ui'
import type { ReviewDecisionFeedback } from '../reviews/ReviewDecisionCard'
import { snapshotQaLabels, snapshotQaVerdicts, type SnapshotQaDecision, type SnapshotQaStatus } from './snapshotQa'
import { submitSnapshotQaDecision } from './tasksApi'


interface TaskSnapshotQaCardProps {
    taskId: string
    qa: SnapshotQaStatus
    onProcessed: (feedback: ReviewDecisionFeedback) => void
}

/** 고정 스냅샷의 QA 판정·재작업 횟수 표시 및 현재 검토 승인·거절 */
export function TaskSnapshotQaCard({ taskId, qa, onProcessed }: TaskSnapshotQaCardProps) {
    const [decision, setDecision] = useState<SnapshotQaDecision | null>(null)
    const [pending, setPending] = useState(false)
    const active = useRef<AbortController | null>(null)
    const rework = qa.status === 'rework_requested'
    const canDecide = qa.review_task_id !== null && (rework || qa.status === 'awaiting_approval')
    const approveLabel = rework ? '재작업 승인' : '최종 채택 승인'

    useEffect(() => () => active.current?.abort(), [])

    /** 다른 화면으로 이동하면 응답을 폐기하고 결정 이후 최신 작업 상세 조회 */
    async function confirmDecision() {
        if (!decision || !qa.review_task_id || active.current) return
        const controller = new AbortController()
        active.current = controller
        setPending(true)
        try {
            await submitSnapshotQaDecision(taskId, qa.review_task_id, decision, controller.signal)
            if (!controller.signal.aborted) onProcessed({ status: 'saved', message: 'QA 결정을 저장했습니다.' })
        } catch (error) {
            if (!controller.signal.aborted) {
                onProcessed({ status: 'error', message: getErrorMessage(error, 'QA 결정을 저장하지 못했습니다.') })
            }
        } finally {
            active.current = null
            if (!controller.signal.aborted) {
                setPending(false)
                setDecision(null)
            }
        }
    }

    return (
        <Panel title="스냅샷 QA" actions={<Badge>{snapshotQaLabels[qa.status]}</Badge>}>
            <p>재작업 {qa.rework_count} / {qa.max_reworks}회</p>
            <p>스냅샷 <code title={qa.snapshot_sha}>{qa.snapshot_sha.slice(0, 12)}</code></p>
            {qa.status === 'waiting_evidence' && <p>승인된 변경 내용과 테스트 보고서가 필요합니다.</p>}
            {qa.result && (
                <>
                    <p><strong>{snapshotQaVerdicts[qa.result.verdict]}</strong> · {qa.result.summary}</p>
                    {qa.result.findings.length > 0 && <ul>{qa.result.findings.map((item, index) => (
                        <li key={`${item.evidence_ref}-${index}`}><code>{item.evidence_ref}</code> {item.description}</li>
                    ))}</ul>}
                </>
            )}
            {canDecide && (
                <div className="task-detail-qa-actions">
                    <Button size="sm" variant="primary" onClick={() => setDecision('approve')}>{approveLabel}</Button>
                    <Button size="sm" variant="secondary" onClick={() => setDecision('reject')}>거절</Button>
                </div>
            )}
            <ConfirmDialog
                open={decision !== null && canDecide}
                title={decision === 'reject' ? 'QA 진행 거절' : approveLabel}
                description={decision === 'reject' ? '현재 계획의 QA 진행을 종료합니다.'
                    : rework ? '같은 스냅샷을 검토하는 재작업 단계가 추가됩니다.' : '현재 QA 결과를 확인하고 계획을 완료합니다.'}
                confirmLabel={decision === 'reject' ? '거절' : approveLabel}
                confirmVariant={decision === 'reject' ? 'danger' : 'primary'}
                isPending={pending}
                onConfirm={() => { void confirmDecision() }}
                onCancel={() => setDecision(null)}
            />
        </Panel>
    )
}
