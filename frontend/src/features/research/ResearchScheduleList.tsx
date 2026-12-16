import { useEffect, useRef, useState } from 'react'

import { getErrorMessage } from '../../shared/api/apiClient'
import { useApiList } from '../../shared/api/useApiList'
import { AlertBanner, Badge, Button, ConfirmDialog, EmptyState, Panel } from '../../shared/ui'
import { formatWebSearchModeLabel } from '../tasks/webSearchMode'
import { ResearchRunTimeline } from './ResearchRunTimeline'
import {
    RESEARCH_SCHEDULES_PATH,
    deleteResearchSchedule,
    saveResearchSchedule,
    type ResearchSchedule,
} from './researchScheduleApi'
import { formatUtcOffset } from './researchTimeFormat'


const PAGE_SIZE = 20


export interface ResearchScheduleListProps {
    page: number
    initiallyOpen: string | null
    eventRevision: number
    onPageChange: (page: number) => void
    onOpenTask: (taskId: string, trigger: HTMLButtonElement) => void
}


/**
 * 등록된 정기 리서치 예약 목록, 활성/중지 전환, 삭제 확인 및 회차 펼침 관리 패널
 *
 * @param props 페이지 번호, 초기 펼침 예약 ID, SSE 리비전 및 페이지/작업 열기 콜백
 * @returns 예약 목록 패널 JSX 요소
 */
export function ResearchScheduleList({
    page,
    initiallyOpen,
    eventRevision,
    onPageChange,
    onOpenTask,
}: ResearchScheduleListProps) {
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
                const updated = await saveResearchSchedule(
                    path,
                    'PATCH',
                    { enabled: !schedule.enabled },
                    controller.signal,
                )
                if (controller.signal.aborted) return
                setChangedSchedule(updated)
            }
            setRefreshCount((count) => count + 1)
        } catch (error) {
            if (!controller.signal.aborted) {
                if (action === 'delete') setDeleteTarget(null)
                setFeedback({
                    error: true,
                    message: getErrorMessage(error, '예약 상태를 변경하지 못했습니다.'),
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
                                                {formatUtcOffset(schedule.utc_offset_minutes)}
                                            </Badge>
                                            <Badge tone={schedule.permission_mode === 'C' ? 'warning' : 'neutral'}>
                                                모드 {schedule.permission_mode}
                                            </Badge>
                                            <Badge tone={schedule.web_search_mode === 'on' ? 'creative' : 'neutral'}>
                                                웹 검색: {formatWebSearchModeLabel(schedule.web_search_mode)}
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
                                        <ResearchRunTimeline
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
