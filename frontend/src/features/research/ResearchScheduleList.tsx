import { AlertBanner, Badge, Button, ConfirmDialog, EmptyState, Panel } from '../../shared/ui'
import { formatWebSearchModeLabel } from '../tasks/webSearchMode'
import { ResearchRunTimeline } from './ResearchRunTimeline'
import { formatUtcOffset } from './researchTimeFormat'
import { useResearchScheduleList } from './useResearchScheduleList'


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
    const {
        state,
        visibleItems,
        hasNextPage,
        openScheduleId,
        toggleExpanded,
        saving,
        deleteTarget,
        setDeleteTarget,
        feedback,
        executeScheduleAction,
        resolveSchedule,
    } = useResearchScheduleList(page, initiallyOpen)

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
                            const schedule = resolveSchedule(item)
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
                                            onClick={() => toggleExpanded(schedule.schedule_id)}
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

                {(page > 0 || hasNextPage) && (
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
                            disabled={!hasNextPage}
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
