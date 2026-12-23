import { useEffect, useRef, useState } from 'react'

import { getErrorMessage } from '../../shared/api/apiClient'
import { useApiList } from '../../shared/api/useApiList'
import {
    buildResearchSchedulesPagePath,
    removeResearchSchedule,
    RESEARCH_SCHEDULES_PAGE_SIZE,
    toggleResearchScheduleEnabled,
    type ResearchSchedule,
} from './researchScheduleApi'


export type ScheduleMutationState = {
    scheduleId: string
    action: 'toggle' | 'delete'
}


/**
 * 정기 리서치 예약 목록 조회, 활성/일시 중지 전환, 삭제 확인 및 펼침 상태 관리 훅
 *
 * @param page 현재 예약 목록 페이지 번호(0부터 시작)
 * @param initiallyOpen 초기 펼침 대상 예약 ID
 * @returns 목록 조회 상태, 표시 항목, 변경·삭제 핸들러 및 피드백
 */
export function useResearchScheduleList(page: number, initiallyOpen: string | null) {
    const [openScheduleId, setOpenScheduleId] = useState(initiallyOpen)
    const [refreshCount, setRefreshCount] = useState(0)
    const [saving, setSaving] = useState<ScheduleMutationState | null>(null)
    const [deleteTarget, setDeleteTarget] = useState<ResearchSchedule | null>(null)
    const [feedback, setFeedback] = useState<{ error: boolean; message: string } | null>(null)
    const [deletedIds, setDeletedIds] = useState<ReadonlySet<string>>(() => new Set())
    const [changedSchedule, setChangedSchedule] = useState<ResearchSchedule | null>(null)
    const pending = useRef<AbortController | null>(null)

    const state = useApiList<ResearchSchedule>(buildResearchSchedulesPagePath(page), refreshCount)

    useEffect(() => () => pending.current?.abort(), [])

    /** 예약 카드의 최근 회차 타임라인 펼침·접힘 전환 */
    function toggleExpanded(scheduleId: string) {
        setOpenScheduleId((current) => current === scheduleId ? null : scheduleId)
    }

    /** 단일 예약의 활성 전환 또는 삭제 요청 실행 후 목록 동기화 */
    async function executeScheduleAction(schedule: ResearchSchedule, action: 'toggle' | 'delete') {
        if (pending.current) return

        const controller = new AbortController()
        pending.current = controller
        setSaving({ scheduleId: schedule.schedule_id, action })
        setFeedback(null)
        try {
            if (action === 'delete') {
                await removeResearchSchedule(schedule.schedule_id, controller.signal)
                if (controller.signal.aborted) return

                setDeletedIds((ids) => new Set([...ids, schedule.schedule_id]))
                setOpenScheduleId((id) => id === schedule.schedule_id ? null : id)
                setDeleteTarget(null)
                setFeedback({ error: false, message: '리서치 예약을 삭제했습니다.' })
            } else {
                const updated = await toggleResearchScheduleEnabled(
                    schedule.schedule_id,
                    !schedule.enabled,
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
    const visibleItems = items.slice(0, RESEARCH_SCHEDULES_PAGE_SIZE)
    const hasNextPage = items.length > RESEARCH_SCHEDULES_PAGE_SIZE

    /** 낙관적 갱신 결과가 있는 예약 항목은 최신 응답으로 치환 반환 */
    function resolveSchedule(item: ResearchSchedule): ResearchSchedule {
        return changedSchedule?.schedule_id === item.schedule_id ? changedSchedule : item
    }

    return {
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
    }
}
