import { useEffect, useRef, useState } from 'react'

import {
    RESEARCH_SCHEDULES_PATH,
    saveResearchSchedule,
    type PermissionMode,
    type ResearchTimeMode,
} from './researchScheduleApi'


export function ResearchScheduleForm({ onRegistered }: { onRegistered: (scheduleId: string) => void }) {
    const [instruction, setInstruction] = useState('')
    const [timeMode, setTimeMode] = useState<ResearchTimeMode>('start_at')
    const [localTime, setLocalTime] = useState('08:00')
    const [leadMinutes, setLeadMinutes] = useState('30')
    const [recoveryWindow, setRecoveryWindow] = useState('60')
    const [maxRetries, setMaxRetries] = useState('2')
    const [permissionMode, setPermissionMode] = useState<PermissionMode>('B')
    const [confirmAutonomous, setConfirmAutonomous] = useState(false)
    const [isSaving, setIsSaving] = useState(false)
    const [feedback, setFeedback] = useState<{ error: boolean; message: string } | null>(null)
    const pending = useRef<AbortController | null>(null)

    useEffect(() => () => pending.current?.abort(), [])

    async function register() {
        if (pending.current || !instruction.trim() || (permissionMode === 'C' && !confirmAutonomous)) return
        const controller = new AbortController()
        pending.current = controller
        setIsSaving(true)
        setFeedback(null)
        try {
            const result = await saveResearchSchedule(RESEARCH_SCHEDULES_PATH, 'POST', {
                instruction: instruction.trim(),
                time_mode: timeMode,
                local_time: localTime,
                utc_offset_minutes: 540,
                lead_minutes: timeMode === 'deliver_by' ? Number(leadMinutes) : undefined,
                recovery_window_minutes: Number(recoveryWindow),
                max_retries: Number(maxRetries),
                permission_mode: permissionMode,
                confirm_autonomous: permissionMode === 'C' && confirmAutonomous,
            }, controller.signal)
            if (controller.signal.aborted) return

            setInstruction('')
            setConfirmAutonomous(false)
            setFeedback({ error: false, message: '리서치 예약을 등록했습니다.' })
            onRegistered(result.schedule_id)
        } catch (error) {
            if (!controller.signal.aborted) {
                setFeedback({ error: true, message: error instanceof Error ? error.message : '예약 등록에 실패했습니다.' })
            }
        } finally {
            pending.current = null
            if (!controller.signal.aborted) setIsSaving(false)
        }
    }

    return (
        <form className="research-schedule-form" onSubmit={(event) => {
            event.preventDefault()
            void register()
        }}>
            <fieldset disabled={isSaving}>
                <legend>매일 반복하는 예약</legend>
                <div>
                    <label htmlFor="research-instruction">조사할 내용</label>
                    <textarea
                        id="research-instruction" rows={3} required value={instruction}
                        onChange={(event) => setInstruction(event.target.value)}
                    />
                </div>
                <div className="research-fields">
                    <div>
                        <label htmlFor="research-time-mode">예약 방식</label>
                        <select id="research-time-mode" value={timeMode}
                            onChange={(event) => setTimeMode(event.target.value as ResearchTimeMode)}>
                            <option value="start_at">지정 시각에 시작</option>
                            <option value="deliver_by">지정 시각까지 전달</option>
                        </select>
                    </div>
                    <div>
                        <label htmlFor="research-local-time">
                            {timeMode === 'deliver_by' ? '전달 목표 시각' : '시작 시각'} (한국 시간)
                        </label>
                        <input id="research-local-time" type="time" required value={localTime}
                            onChange={(event) => setLocalTime(event.target.value)} />
                    </div>
                    {timeMode === 'deliver_by' && (
                        <div>
                            <label htmlFor="research-lead">사전 시작 (분)</label>
                            <input id="research-lead" type="number" min={1} max={1439} step={1}
                                required value={leadMinutes} onChange={(event) => setLeadMinutes(event.target.value)} />
                        </div>
                    )}
                    <div>
                        <label htmlFor="research-recovery">누락 복구 유예 (분)</label>
                        <input id="research-recovery" type="number" min={0} max={1440} step={1} required
                            value={recoveryWindow} onChange={(event) => setRecoveryWindow(event.target.value)} />
                    </div>
                    <div>
                        <label htmlFor="research-retries">최대 재시도 횟수</label>
                        <input id="research-retries" type="number" min={0} max={5} step={1} required
                            value={maxRetries} onChange={(event) => setMaxRetries(event.target.value)} />
                    </div>
                    <div>
                        <label htmlFor="research-permission">권한 모드</label>
                        <select id="research-permission" value={permissionMode} onChange={(event) => {
                            setPermissionMode(event.target.value as PermissionMode)
                            setConfirmAutonomous(false)
                        }}>
                            <option value="A">A · 승인형</option>
                            <option value="B">B · 반자율형</option>
                            <option value="C">C · 자율형</option>
                        </select>
                    </div>
                </div>
                {permissionMode === 'C' && (
                    <label>
                        <input type="checkbox" required checked={confirmAutonomous}
                            onChange={(event) => setConfirmAutonomous(event.target.checked)} />
                        {' '}이 예약의 매일 실행에 권한 모드 C 사용을 확인합니다.
                    </label>
                )}
                <button type="submit" disabled={!instruction.trim() || (permissionMode === 'C' && !confirmAutonomous)}>
                    {isSaving ? '저장 중…' : '예약 등록'}
                </button>
            </fieldset>
            {feedback && <p role={feedback.error ? 'alert' : 'status'}>{feedback.message}</p>}
        </form>
    )
}
