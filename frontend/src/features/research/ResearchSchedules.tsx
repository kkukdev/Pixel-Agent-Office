import { useState } from 'react'

import { ResearchScheduleForm } from './ResearchScheduleForm'
import { ResearchScheduleList } from './ResearchScheduleList'
import './ResearchSchedules.css'


export interface ResearchSchedulesProps {
    eventRevision: number
    onOpenTask: (taskId: string, trigger: HTMLButtonElement) => void
}


/**
 * 정기 리서치 예약 등록 폼과 예약 목록·회차 타임라인 대시보드 컨테이너
 *
 * @param props SSE 갱신 리비전 및 작업 상세 열기 콜백
 * @returns 정기 리서치 대시보드 JSX 요소
 */
export function ResearchSchedules({
    eventRevision,
    onOpenTask,
}: ResearchSchedulesProps) {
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
