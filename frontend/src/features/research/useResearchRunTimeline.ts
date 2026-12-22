import { useEffect, useState } from 'react'

import { useApiList } from '../../shared/api/useApiList'
import { buildResearchScheduleRunsPath, type ResearchRun } from './researchScheduleApi'


export const RESEARCH_RUN_POLL_INTERVAL_MS = 60_000


/**
 * 지정 예약의 실행 회차 목록 조회, SSE 리비전 재조회 및 1분 주기 전달 목표 경과 동기화 훅
 *
 * @param scheduleId 조회할 정기 리서치 예약 ID
 * @param eventRevision SSE 이벤트·재연결로 증가하는 갱신 리비전
 * @returns 회차 목록 조회 상태 및 수동 새로고침 핸들러
 */
export function useResearchRunTimeline(scheduleId: string, eventRevision: number) {
    const [refreshCount, setRefreshCount] = useState(0)
    const url = buildResearchScheduleRunsPath(scheduleId)
    const state = useApiList<ResearchRun>(url, eventRevision + refreshCount)

    useEffect(() => {
        // 작업 이벤트가 없어도 열린 회차의 전달 목표 경과 상태 주기적 갱신
        const timer = window.setInterval(
            () => setRefreshCount((count) => count + 1),
            RESEARCH_RUN_POLL_INTERVAL_MS,
        )
        return () => window.clearInterval(timer)
    }, [])

    /** 실행 회차 목록 수동 재조회 */
    function refreshRuns() {
        setRefreshCount((count) => count + 1)
    }

    return {
        state,
        refreshRuns,
    }
}
