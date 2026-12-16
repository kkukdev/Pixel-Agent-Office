import { useEffect, useState } from 'react'

import { useApiList } from '../../shared/api/useApiList'
import { AlertBanner, Badge, Button, EmptyState, getTaskStatusTone } from '../../shared/ui'
import { statusLabels } from '../tasks/taskStatusLabels'
import {
    RESEARCH_SCHEDULES_PATH,
    type ResearchRun,
    type ResearchSchedule,
} from './researchScheduleApi'
import { DELIVERY_STATUS_META, formatScheduleLocalTime } from './researchTimeFormat'
import './ResearchRunTimeline.css'


export interface ResearchRunTimelineProps {
    schedule: ResearchSchedule
    eventRevision: number
    onOpenTask: (taskId: string, trigger: HTMLButtonElement) => void
}


/**
 * 정기 리서치 예약의 최근 실행 회차 및 재시도 이력 타임라인 패널
 *
 * @param props 대상 예약 설정, SSE 리비전 및 작업 상세 열기 콜백
 * @returns 실행 회차 목록 JSX 요소
 */
export function ResearchRunTimeline({
    schedule,
    eventRevision,
    onOpenTask,
}: ResearchRunTimelineProps) {
    const [refreshCount, setRefreshCount] = useState(0)
    const url = `${RESEARCH_SCHEDULES_PATH}/${encodeURIComponent(schedule.schedule_id)}/runs`
    const state = useApiList<ResearchRun>(url, eventRevision + refreshCount)

    useEffect(() => {
        // 작업 이벤트가 없어도 열린 회차의 전달 목표 경과 상태 주기적 갱신
        const timer = window.setInterval(() => setRefreshCount((count) => count + 1), 60_000)
        return () => window.clearInterval(timer)
    }, [])

    function localTime(value: string) {
        return formatScheduleLocalTime(value, schedule.utc_offset_minutes)
    }

    return (
        <div className="research-runs">
            <div className="research-runs-header">
                <h4 className="research-runs-title">최근 실행 회차</h4>
                <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => setRefreshCount((count) => count + 1)}
                    isLoading={state.status === 'loading'}
                >
                    회차 새로고침
                </Button>
            </div>

            {state.status === 'loading' && (
                <p className="research-status-text" role="status">실행 회차를 불러오는 중입니다.</p>
            )}
            {state.status === 'error' && (
                <AlertBanner tone="danger" compact>{state.message}</AlertBanner>
            )}
            {state.status === 'ready' && (state.items.length === 0 ? (
                <EmptyState
                    compact
                    title="아직 실행된 회차가 없습니다"
                    description="예정된 시각이 되면 첫 리서치 회차가 자동으로 생성됩니다."
                />
            ) : (
                <ul className="research-run-list">
                    {state.items.map((run) => {
                        const delivery = run.delivery_status ? DELIVERY_STATUS_META[run.delivery_status] : null
                        const statusTone = getTaskStatusTone(run.status)
                        const delayedEnqueue = Date.parse(run.enqueued_at) - Date.parse(run.scheduled_start_at) >= 60_000

                        return (
                            <li key={run.task_id} className="research-run-card">
                                <div className="research-run-top">
                                    <div className="research-run-heading">
                                        <span className="research-run-date">{run.local_date}</span>
                                        <Badge tone={statusTone} dot>
                                            {statusLabels[run.status] ?? run.status}
                                        </Badge>
                                        {delivery && (
                                            <Badge tone={delivery.tone} dot>
                                                {delivery.label}
                                            </Badge>
                                        )}
                                    </div>
                                    <Button
                                        variant="secondary"
                                        size="sm"
                                        aria-haspopup="dialog"
                                        onClick={(event) => onOpenTask(run.task_id, event.currentTarget)}
                                    >
                                        {run.status === 'completed' ? '결과 보기' : '작업 보기'}
                                    </Button>
                                </div>

                                <dl className="research-run-times">
                                    <div className="research-run-time-item">
                                        <dt>예정 시작</dt>
                                        <dd>{localTime(run.scheduled_start_at)}</dd>
                                    </div>
                                    <div className="research-run-time-item">
                                        <dt>대기열 등록</dt>
                                        <dd>
                                            {localTime(run.enqueued_at)}
                                            {delayedEnqueue && (
                                                <span className="research-run-delay-note">지연 등록</span>
                                            )}
                                        </dd>
                                    </div>
                                    {run.delivery_due_at && (
                                        <div className="research-run-time-item">
                                            <dt>전달 목표</dt>
                                            <dd>{localTime(run.delivery_due_at)}</dd>
                                        </div>
                                    )}
                                    {run.completed_at && (
                                        <div className="research-run-time-item">
                                            <dt>완료 시각</dt>
                                            <dd>{localTime(run.completed_at)}</dd>
                                        </div>
                                    )}
                                    {run.next_retry_at && (
                                        <div className="research-run-time-item">
                                            <dt>다음 재시도</dt>
                                            <dd>{localTime(run.next_retry_at)}</dd>
                                        </div>
                                    )}
                                </dl>

                                {run.attempts?.length > 0 && (
                                    <details className="research-attempts">
                                        <summary>
                                            <span>실행 시도 이력</span>
                                            <Badge tone="neutral" mono>
                                                {run.attempts.length} / {run.max_retries + 1}회
                                            </Badge>
                                        </summary>
                                        <ol className="research-attempt-timeline">
                                            {run.attempts.map((attempt) => {
                                                const failed = Boolean(attempt.error_code)
                                                return (
                                                    <li key={attempt.attempt_number} className="research-attempt-item">
                                                        <div className="research-attempt-rail" aria-hidden="true">
                                                            <span
                                                                className={`research-attempt-node research-attempt-node--${failed ? 'danger' : 'success'}`}
                                                            >
                                                                {attempt.attempt_number}
                                                            </span>
                                                            <span className="research-attempt-line" />
                                                        </div>
                                                        <div className="research-attempt-body">
                                                            <span className="research-attempt-time">
                                                                {localTime(attempt.finished_at)}
                                                            </span>
                                                            <Badge tone={failed ? 'danger' : 'success'}>
                                                                {failed ? `실패 (${attempt.error_code})` : '완료'}
                                                            </Badge>
                                                            {attempt.retry_at && (
                                                                <span className="research-attempt-retry">
                                                                    재시도 예정 {localTime(attempt.retry_at)}
                                                                </span>
                                                            )}
                                                        </div>
                                                    </li>
                                                )
                                            })}
                                        </ol>
                                    </details>
                                )}
                            </li>
                        )
                    })}
                </ul>
            ))}
        </div>
    )
}
