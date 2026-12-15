import { useEffect, useRef, useState } from 'react'

import { useApiList } from '../../shared/api/useApiList'
import {
    AlertBanner,
    Badge,
    Button,
    ConfirmDialog,
    EmptyState,
    Panel,
    getTaskStatusTone,
    type BadgeTone,
} from '../../shared/ui'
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
import './ResearchSchedules.css'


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

const deliveryMeta: Record<DeliveryStatus, { label: string; tone: BadgeTone }> = {
    pending: { label: '전달 대기', tone: 'brand' },
    on_time: { label: '정시 완료', tone: 'success' },
    late: { label: '지연 완료', tone: 'warning' },
    overdue: { label: '목표 시각 지남', tone: 'danger' },
    undelivered: { label: '미전달', tone: 'danger' },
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
                        const delivery = run.delivery_status ? deliveryMeta[run.delivery_status] : null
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
    const [deleteTarget, setDeleteTarget] = useState<ResearchSchedule | null>(null)
    const [feedback, setFeedback] = useState<{ error: boolean; message: string } | null>(null)
    const [deletedIds, setDeletedIds] = useState<ReadonlySet<string>>(() => new Set())
    const [changedSchedule, setChangedSchedule] = useState<ResearchSchedule | null>(null)
    const pending = useRef<AbortController | null>(null)
    const state = useApiList<ResearchSchedule>(
        `${RESEARCH_SCHEDULES_PATH}?limit=${PAGE_SIZE + 1}&offset=${page * PAGE_SIZE}`,
        refreshCount,
    )

    useEffect(() => () => pending.current?.abort(), [])

    async function executeScheduleAction(schedule: ResearchSchedule, action: 'toggle' | 'delete') {
        if (pending.current) return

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
                setDeleteTarget(null)
                setFeedback({ error: false, message: '리서치 예약을 삭제했습니다.' })
            } else {
                const updated = await saveResearchSchedule(path, 'PATCH', { enabled: !schedule.enabled }, controller.signal)
                if (controller.signal.aborted) return
                setChangedSchedule(updated)
            }
            setRefreshCount((count) => count + 1)
        } catch (error) {
            if (!controller.signal.aborted) {
                if (action === 'delete') setDeleteTarget(null)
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

    const items = state.status === 'ready'
        ? state.items.filter((item) => !deletedIds.has(item.schedule_id))
        : []
    const visibleItems = items.slice(0, PAGE_SIZE)

    return (
        <Panel
            title="등록된 예약 및 실행 회차"
            subtitle="활성 상태를 전환하거나 각 예약의 일별 실행·전달 이력을 확인할 수 있습니다."
            actions={
                state.status === 'ready' ? (
                    <Badge tone="neutral" mono>{visibleItems.length}건</Badge>
                ) : undefined
            }
        >
            <div className="research-list-body">
                {state.status === 'loading' && (
                    <p className="research-status-text" role="status">등록된 예약을 불러오는 중입니다.</p>
                )}
                {state.status === 'error' && (
                    <AlertBanner tone="danger" compact>{state.message}</AlertBanner>
                )}
                {feedback && (
                    <AlertBanner tone={feedback.error ? 'danger' : 'success'} compact>
                        {feedback.message}
                    </AlertBanner>
                )}
                {state.status === 'ready' && visibleItems.length === 0 && (
                    <EmptyState
                        title="등록된 리서치 예약이 없습니다"
                        description="왼쪽 예약 등록 폼에서 매일 실행할 리서치 주제와 시각을 추가해 보세요."
                    />
                )}

                {visibleItems.length > 0 && (
                    <div className="research-schedule-cards">
                        {visibleItems.map((item) => {
                            const schedule = changedSchedule?.schedule_id === item.schedule_id ? changedSchedule : item
                            const expanded = openScheduleId === schedule.schedule_id
                            const isToggling = saving?.scheduleId === schedule.schedule_id && saving.action === 'toggle'
                            const isDeleting = saving?.scheduleId === schedule.schedule_id && saving.action === 'delete'

                            return (
                                <article
                                    key={schedule.schedule_id}
                                    className={`research-schedule-card${schedule.enabled ? '' : ' research-schedule-card--paused'}`}
                                >
                                    <div className="research-schedule-top">
                                        <div className="research-schedule-badges">
                                            <Badge tone={schedule.enabled ? 'success' : 'neutral'} dot>
                                                {schedule.enabled ? '활성' : '일시 중지'}
                                            </Badge>
                                            <Badge tone={schedule.time_mode === 'deliver_by' ? 'creative' : 'brand'} mono>
                                                매일 {schedule.local_time} {schedule.time_mode === 'deliver_by' ? '전달 목표' : '시작'}
                                            </Badge>
                                            <Badge tone="neutral" mono>
                                                {formatOffset(schedule.utc_offset_minutes)}
                                            </Badge>
                                            <Badge tone={schedule.permission_mode === 'C' ? 'warning' : 'neutral'}>
                                                모드 {schedule.permission_mode}
                                            </Badge>
                                        </div>
                                    </div>

                                    <p className="research-schedule-instruction">{schedule.instruction}</p>

                                    <div className="research-schedule-meta">
                                        {schedule.lead_minutes !== null && (
                                            <span className="research-meta-chip">
                                                사전 시작 {schedule.lead_minutes}분 전
                                            </span>
                                        )}
                                        <span className="research-meta-chip">
                                            {schedule.recovery_window_minutes === 0
                                                ? '예정 시각에만 등록'
                                                : `복구 유예 ${schedule.recovery_window_minutes}분`}
                                        </span>
                                        <span className="research-meta-chip">
                                            최대 재시도 {schedule.max_retries}회
                                        </span>
                                    </div>

                                    <div className="research-actions">
                                        <Button
                                            variant={expanded ? 'primary' : 'secondary'}
                                            size="sm"
                                            aria-expanded={expanded}
                                            onClick={() => setOpenScheduleId(expanded ? null : schedule.schedule_id)}
                                        >
                                            {expanded ? '회차 접기' : '최근 회차 보기'}
                                        </Button>
                                        <Button
                                            variant="secondary"
                                            size="sm"
                                            disabled={saving !== null}
                                            isLoading={isToggling}
                                            onClick={() => void executeScheduleAction(schedule, 'toggle')}
                                        >
                                            {isToggling ? '변경 중…' : (schedule.enabled ? '일시 중지' : '재개')}
                                        </Button>
                                        <Button
                                            variant="danger"
                                            size="sm"
                                            disabled={saving !== null}
                                            isLoading={isDeleting}
                                            onClick={() => setDeleteTarget(schedule)}
                                        >
                                            {isDeleting ? '삭제 중…' : '예약 삭제'}
                                        </Button>
                                    </div>

                                    {expanded && (
                                        <ResearchRuns
                                            schedule={schedule}
                                            eventRevision={eventRevision}
                                            onOpenTask={onOpenTask}
                                        />
                                    )}
                                </article>
                            )
                        })}
                    </div>
                )}

                {(page > 0 || items.length > PAGE_SIZE) && (
                    <nav className="research-pagination" aria-label="리서치 예약 목록 페이지">
                        <Button
                            variant="secondary"
                            size="sm"
                            disabled={page === 0}
                            onClick={() => onPageChange(page - 1)}
                        >
                            ← 이전
                        </Button>
                        <span className="research-pagination-page">페이지 {page + 1}</span>
                        <Button
                            variant="secondary"
                            size="sm"
                            disabled={items.length <= PAGE_SIZE}
                            onClick={() => onPageChange(page + 1)}
                        >
                            다음 →
                        </Button>
                    </nav>
                )}
            </div>

            <ConfirmDialog
                open={deleteTarget !== null}
                title="정기 리서치 예약 삭제"
                description={
                    deleteTarget ? (
                        <>
                            <p>
                                이 예약을 삭제하면 앞으로 새 회차 생성이 중단됩니다. 이미 생성된 작업과 리서치 결과는 그대로 보존됩니다.
                            </p>
                            <p className="research-delete-excerpt">{deleteTarget.instruction}</p>
                        </>
                    ) : null
                }
                confirmLabel="예약 삭제"
                cancelLabel="취소"
                confirmVariant="danger"
                isPending={saving?.action === 'delete'}
                onConfirm={() => {
                    if (deleteTarget) {
                        void executeScheduleAction(deleteTarget, 'delete')
                    }
                }}
                onCancel={() => setDeleteTarget(null)}
            />
        </Panel>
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
        <div className="research-dashboard">
            <ResearchScheduleForm
                onRegistered={(scheduleId) => {
                    setPage(0)
                    setRegisteredId(scheduleId)
                }}
            />
            <ResearchScheduleList
                key={`${page}:${registeredId ?? ''}`}
                page={page}
                initiallyOpen={registeredId}
                eventRevision={eventRevision}
                onPageChange={setPage}
                onOpenTask={onOpenTask}
            />
        </div>
    )
}
