import { useEffect, useRef, useState } from 'react'

import { useApiList } from '../../shared/api/useApiList'
import { statusLabels } from '../tasks/taskStatusLabels'
import { ResearchScheduleForm } from './ResearchScheduleForm'
import {
    RESEARCH_SCHEDULES_PATH,
    deleteResearchSchedule,
    saveResearchSchedule,
    type DeliveryStatus,
    type ResearchRun,
    type ResearchSchedule,
} from './researchScheduleApi'


const PAGE_SIZE = 20
const runTimeFormat = new Intl.DateTimeFormat('ko-KR', {
    timeZone: 'UTC',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hourCycle: 'h23',
})
const deliveryLabels: Record<DeliveryStatus, string> = {
    pending: '전달 대기',
    on_time: '목표 시각 내 완료',
    late: '목표 시각 이후 완료',
    overdue: '목표 시각 지남',
    undelivered: '미전달',
}


function formatOffset(minutes: number): string {
    const absolute = Math.abs(minutes)
    const hours = String(Math.floor(absolute / 60)).padStart(2, '0')
    const remainder = String(absolute % 60).padStart(2, '0')
    return `UTC${minutes < 0 ? '-' : '+'}${hours}:${remainder}`
}


function ResearchRuns({
    schedule,
    eventRevision,
    onOpenTask,
}: {
    schedule: ResearchSchedule
    eventRevision: number
    onOpenTask: (taskId: string, trigger: HTMLButtonElement) => void
}) {
    const [refreshCount, setRefreshCount] = useState(0)
    const url = `${RESEARCH_SCHEDULES_PATH}/${encodeURIComponent(schedule.schedule_id)}/runs`
    const state = useApiList<ResearchRun>(url, eventRevision + refreshCount)

    useEffect(() => {
        // 작업 이벤트가 없어도 열린 회차의 전달 목표 경과 상태를 갱신한다.
        const timer = window.setInterval(() => setRefreshCount((count) => count + 1), 60_000)
        return () => window.clearInterval(timer)
    }, [])

    function localTime(value: string) {
        return runTimeFormat.format(new Date(Date.parse(value) + schedule.utc_offset_minutes * 60_000))
    }

    return (
        <div className="research-runs">
            <button type="button" onClick={() => setRefreshCount((count) => count + 1)}>회차 새로고침</button>
            {state.status === 'loading' && <p role="status">회차를 불러오는 중입니다.</p>}
            {state.status === 'error' && <p role="alert">{state.message}</p>}
            {state.status === 'ready' && (state.items.length === 0 ? (
                <p>아직 실행된 회차가 없습니다.</p>
            ) : (
                <ul className="research-run-list">
                    {state.items.map((run) => (
                        <li key={run.task_id}>
                            <p>
                                <strong>{run.local_date}</strong> · {statusLabels[run.status] ?? run.status}
                                {run.delivery_status && ` · ${deliveryLabels[run.delivery_status]}`}
                            </p>
                            <dl className="research-run-times">
                                <div><dt>예정 시작</dt><dd>{localTime(run.scheduled_start_at)}</dd></div>
                                <div>
                                    <dt>대기열 등록</dt>
                                    <dd>
                                        {localTime(run.enqueued_at)}
                                        {Date.parse(run.enqueued_at) - Date.parse(run.scheduled_start_at) >= 60_000
                                            && ' · 예약 시각 이후'}
                                    </dd>
                                </div>
                                {run.delivery_due_at && (
                                    <div><dt>전달 목표</dt><dd>{localTime(run.delivery_due_at)}</dd></div>
                                )}
                                {run.completed_at && (
                                    <div><dt>완료</dt><dd>{localTime(run.completed_at)}</dd></div>
                                )}
                                {run.next_retry_at && (
                                    <div><dt>다음 재시도</dt><dd>{localTime(run.next_retry_at)}</dd></div>
                                )}
                            </dl>
                            {run.attempts?.length > 0 && (
                                <details>
                                    <summary>실행 시도 {run.attempts.length}/{run.max_retries + 1}회</summary>
                                    <ol>
                                        {run.attempts.map((attempt) => (
                                            <li key={attempt.attempt_number}>
                                                {localTime(attempt.finished_at)} · {attempt.error_code
                                                    ? `실패 (${attempt.error_code})`
                                                    : '완료'}
                                                {attempt.retry_at && ` · 재시도 예정 ${localTime(attempt.retry_at)}`}
                                            </li>
                                        ))}
                                    </ol>
                                </details>
                            )}
                            <button type="button" aria-haspopup="dialog"
                                onClick={(event) => onOpenTask(run.task_id, event.currentTarget)}>
                                {run.status === 'completed' ? '결과 보기' : '작업 보기'}
                            </button>
                        </li>
                    ))}
                </ul>
            ))}
        </div>
    )
}


function ResearchScheduleList({
    page,
    initiallyOpen,
    eventRevision,
    onPageChange,
    onOpenTask,
}: {
    page: number
    initiallyOpen: string | null
    eventRevision: number
    onPageChange: (page: number) => void
    onOpenTask: (taskId: string, trigger: HTMLButtonElement) => void
}) {
    const [openScheduleId, setOpenScheduleId] = useState(initiallyOpen)
    const [refreshCount, setRefreshCount] = useState(0)
    const [saving, setSaving] = useState<{ scheduleId: string; action: 'toggle' | 'delete' } | null>(null)
    const [feedback, setFeedback] = useState<{ error: boolean; message: string } | null>(null)
    const [deletedIds, setDeletedIds] = useState<ReadonlySet<string>>(() => new Set())
    const [changedSchedule, setChangedSchedule] = useState<ResearchSchedule | null>(null)
    const pending = useRef<AbortController | null>(null)
    const state = useApiList<ResearchSchedule>(
        `${RESEARCH_SCHEDULES_PATH}?limit=${PAGE_SIZE + 1}&offset=${page * PAGE_SIZE}`,
        refreshCount,
    )

    useEffect(() => () => pending.current?.abort(), [])

    async function changeSchedule(schedule: ResearchSchedule, action: 'toggle' | 'delete') {
        if (pending.current) return
        if (action === 'delete' && !window.confirm(
            '이 예약을 삭제할까요? 새 회차 생성이 중단됩니다. 이미 생성된 작업과 결과는 보존됩니다.',
        )) return

        const controller = new AbortController()
        pending.current = controller
        setSaving({ scheduleId: schedule.schedule_id, action })
        setFeedback(null)
        try {
            const path = `${RESEARCH_SCHEDULES_PATH}/${encodeURIComponent(schedule.schedule_id)}`
            if (action === 'delete') {
                await deleteResearchSchedule(path, controller.signal)
                if (controller.signal.aborted) return

                setDeletedIds((ids) => new Set([...ids, schedule.schedule_id]))
                setOpenScheduleId((id) => id === schedule.schedule_id ? null : id)
                setFeedback({ error: false, message: '리서치 예약을 삭제했습니다.' })
            } else {
                const updated = await saveResearchSchedule(path, 'PATCH', { enabled: !schedule.enabled }, controller.signal)
                if (controller.signal.aborted) return
                setChangedSchedule(updated)
            }
            setRefreshCount((count) => count + 1)
        } catch (error) {
            if (!controller.signal.aborted) {
                setFeedback({
                    error: true,
                    message: error instanceof Error ? error.message : '예약 상태를 변경하지 못했습니다.',
                })
            }
        } finally {
            pending.current = null
            if (!controller.signal.aborted) setSaving(null)
        }
    }

    const items = state.status === 'ready' ? state.items.filter((item) => !deletedIds.has(item.schedule_id)) : []

    return (
        <div className="research-schedule-list">
            <h3>등록된 예약</h3>
            {state.status === 'loading' && <p role="status">예약을 불러오는 중입니다.</p>}
            {state.status === 'error' && <p role="alert">{state.message}</p>}
            {feedback && <p role={feedback.error ? 'alert' : 'status'}>{feedback.message}</p>}
            {state.status === 'ready' && items.length === 0 && <p>등록된 리서치 예약이 없습니다.</p>}
            {items.slice(0, PAGE_SIZE).map((item) => {
                const schedule = changedSchedule?.schedule_id === item.schedule_id ? changedSchedule : item
                const expanded = openScheduleId === schedule.schedule_id
                return (
                    <article key={schedule.schedule_id} className="research-schedule">
                        <p className="task-instruction">{schedule.instruction}</p>
                        <p>
                            매일 {schedule.local_time} {schedule.time_mode === 'deliver_by' ? '전달 목표' : '시작'}
                            {' · '}{formatOffset(schedule.utc_offset_minutes)}
                            {' · '}{schedule.enabled ? '활성' : '일시 중지'}
                        </p>
                        <p>
                            {schedule.lead_minutes !== null && `${schedule.lead_minutes}분 전 시작 · `}
                            {schedule.recovery_window_minutes === 0
                                ? '예정 시각에만 등록'
                                : `복구 유예 ${schedule.recovery_window_minutes}분`}
                            {' · 권한 '}{schedule.permission_mode}
                            {' · 최대 재시도 '}{schedule.max_retries}회
                        </p>
                        <div className="research-actions">
                            <button type="button" disabled={saving !== null}
                                onClick={() => void changeSchedule(schedule, 'toggle')}>
                                {saving?.scheduleId === schedule.schedule_id && saving.action === 'toggle'
                                    ? '변경 중…'
                                    : (schedule.enabled ? '일시 중지' : '재개')}
                            </button>
                            <button type="button" aria-expanded={expanded}
                                onClick={() => setOpenScheduleId(expanded ? null : schedule.schedule_id)}>
                                {expanded ? '회차 접기' : '최근 회차 보기'}
                            </button>
                            <button type="button" disabled={saving !== null}
                                onClick={() => void changeSchedule(schedule, 'delete')}>
                                {saving?.scheduleId === schedule.schedule_id && saving.action === 'delete'
                                    ? '삭제 중…'
                                    : '예약 삭제'}
                            </button>
                        </div>
                        {expanded && <ResearchRuns schedule={schedule} eventRevision={eventRevision} onOpenTask={onOpenTask} />}
                    </article>
                )
            })}
            {(page > 0 || items.length > PAGE_SIZE) && (
                <nav className="research-actions" aria-label="리서치 예약 목록 페이지">
                    <button type="button" disabled={page === 0} onClick={() => onPageChange(page - 1)}>이전</button>
                    <button type="button" disabled={items.length <= PAGE_SIZE} onClick={() => onPageChange(page + 1)}>다음</button>
                </nav>
            )}
        </div>
    )
}


export function ResearchSchedules({
    eventRevision,
    onOpenTask,
}: {
    eventRevision: number
    onOpenTask: (taskId: string, trigger: HTMLButtonElement) => void
}) {
    const [page, setPage] = useState(0)
    const [registeredId, setRegisteredId] = useState<string | null>(null)

    return (
        <section className="office-panel research-schedules" aria-labelledby="research-schedules-title">
            <h2 id="research-schedules-title">정기 리서치</h2>
            <ResearchScheduleForm onRegistered={(scheduleId) => {
                setPage(0)
                setRegisteredId(scheduleId)
            }} />
            <ResearchScheduleList
                key={`${page}:${registeredId ?? ''}`}
                page={page}
                initiallyOpen={registeredId}
                eventRevision={eventRevision}
                onPageChange={setPage}
                onOpenTask={onOpenTask}
            />
        </section>
    )
}
