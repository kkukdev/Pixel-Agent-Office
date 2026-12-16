import { useEffect, useRef, useState } from 'react'

import { getErrorMessage } from '../../shared/api/apiClient'
import { AlertBanner, Badge, Button, Panel, Tabs, type TabOption } from '../../shared/ui'
import { PermissionModeSelector } from '../tasks/PermissionModeSelector'
import { useWebSearchDefaults, type WebSearchMode } from '../tasks/webSearchMode'
import { WebSearchModeSelector } from '../tasks/WebSearchModeSelector'
import {
    RESEARCH_SCHEDULES_PATH,
    saveResearchSchedule,
    type PermissionMode,
    type ResearchTimeMode,
} from './researchScheduleApi'
import { computeLeadStartPreview } from './researchTimeFormat'
import './ResearchScheduleForm.css'


const TIME_MODE_OPTIONS: TabOption<ResearchTimeMode>[] = [
    { value: 'start_at', label: '지정 시각 시작' },
    { value: 'deliver_by', label: '지정 시각 전달 목표' },
]


/**
 * 매일 반복 실행할 정기 리서치 예약 신규 등록 폼 패널
 *
 * @param props 등록 완료 시 생성된 예약 ID를 전달하는 콜백
 * @returns 예약 등록 폼 패널 JSX 요소
 */
export function ResearchScheduleForm({ onRegistered }: { onRegistered: (scheduleId: string) => void }) {
    const [instruction, setInstruction] = useState('')
    const [timeMode, setTimeMode] = useState<ResearchTimeMode>('start_at')
    const [localTime, setLocalTime] = useState('08:00')
    const [leadMinutes, setLeadMinutes] = useState('30')
    const [recoveryWindow, setRecoveryWindow] = useState('60')
    const [maxRetries, setMaxRetries] = useState('2')
    const [permissionMode, setPermissionMode] = useState<PermissionMode>('B')
    const [webSearchOverride, setWebSearchOverride] = useState<WebSearchMode | null>(null)
    const [confirmAutonomous, setConfirmAutonomous] = useState(false)
    const [isSaving, setIsSaving] = useState(false)
    const [feedback, setFeedback] = useState<{ error: boolean; message: string } | null>(null)
    const pending = useRef<AbortController | null>(null)
    const searchDefaults = useWebSearchDefaults()
    const roleDefaultSearchMode = searchDefaults.defaultForRole('researcher')
    const webSearchMode = webSearchOverride ?? roleDefaultSearchMode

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
                web_search_mode: webSearchMode,
                confirm_autonomous: permissionMode === 'C' && confirmAutonomous,
            }, controller.signal)
            if (controller.signal.aborted) return

            setInstruction('')
            setConfirmAutonomous(false)
            setFeedback({ error: false, message: '리서치 예약을 등록했습니다.' })
            onRegistered(result.schedule_id)
        } catch (error) {
            if (!controller.signal.aborted) {
                setFeedback({ error: true, message: getErrorMessage(error, '예약 등록에 실패했습니다.') })
            }
        } finally {
            pending.current = null
            if (!controller.signal.aborted) setIsSaving(false)
        }
    }

    const leadStartPreview = timeMode === 'deliver_by'
        ? computeLeadStartPreview(localTime, leadMinutes)
        : null

    return (
        <Panel
            title="새 예약 등록"
            subtitle="매일 반복 실행할 조사 내용과 시각 정책을 설정합니다."
            actions={<Badge tone="creative" mono>KST · UTC+09:00</Badge>}
        >
            <form
                className="research-schedule-form"
                onSubmit={(event) => {
                    event.preventDefault()
                    void register()
                }}
            >
                <fieldset className="research-form-fieldset" disabled={isSaving}>
                    <div className="research-field">
                        <label htmlFor="research-instruction">조사할 내용</label>
                        <textarea
                            id="research-instruction"
                            rows={3}
                            required
                            placeholder="예: 어제 발표된 주요 보안 취약점과 대응 패치 동향을 핵심 요약해 주세요."
                            value={instruction}
                            onChange={(event) => setInstruction(event.target.value)}
                        />
                    </div>

                    <div className="research-field">
                        <span className="research-field-label">시간 기준 방식</span>
                        <Tabs
                            ariaLabel="리서치 예약 시간 방식"
                            variant="segmented"
                            options={TIME_MODE_OPTIONS}
                            value={timeMode}
                            onChange={setTimeMode}
                        />
                        <p className="research-field-hint">
                            {timeMode === 'deliver_by'
                                ? '목표 시각까지 결과를 받아볼 수 있도록 사전 시작(분)만큼 미리 조사를 시작합니다.'
                                : '설정한 한국 시각(KST)이 되면 즉시 리서치 작업을 대기열에 등록해 시작합니다.'}
                        </p>
                        <div className="research-time-mode-preview" aria-live="polite">
                            {timeMode === 'deliver_by' ? (
                                leadStartPreview ? (
                                    <>
                                        <Badge tone="creative">전달 목표</Badge>
                                        <span>
                                            매일 <strong>{leadStartPreview}</strong> 시작 → <strong>{localTime}</strong> 목표
                                        </span>
                                    </>
                                ) : (
                                    <span>유효한 목표 시각과 사전 시작(1~1439분)을 입력해 주세요.</span>
                                )
                            ) : (
                                <>
                                    <Badge tone="brand">정시 시작</Badge>
                                    <span>매일 <strong>{localTime}</strong> (KST) 시작</span>
                                </>
                            )}
                        </div>
                    </div>

                    <div className="research-fields-grid">
                        <div className="research-field">
                            <label htmlFor="research-local-time">
                                {timeMode === 'deliver_by' ? '전달 목표 시각' : '시작 시각'}
                            </label>
                            <input
                                id="research-local-time"
                                type="time"
                                required
                                value={localTime}
                                onChange={(event) => setLocalTime(event.target.value)}
                            />
                            <p className="research-field-hint">한국 시각(KST) 기준</p>
                        </div>

                        {timeMode === 'deliver_by' && (
                            <div className="research-field">
                                <label htmlFor="research-lead">사전 시작 (분)</label>
                                <input
                                    id="research-lead"
                                    type="number"
                                    min={1}
                                    max={1439}
                                    step={1}
                                    required
                                    value={leadMinutes}
                                    onChange={(event) => setLeadMinutes(event.target.value)}
                                />
                                <p className="research-field-hint">목표보다 일찍 시작할 여유 시간</p>
                            </div>
                        )}

                        <div className="research-field">
                            <label htmlFor="research-recovery">누락 복구 유예 (분)</label>
                            <input
                                id="research-recovery"
                                type="number"
                                min={0}
                                max={1440}
                                step={1}
                                required
                                value={recoveryWindow}
                                onChange={(event) => setRecoveryWindow(event.target.value)}
                            />
                            <p className="research-field-hint">0이면 예정 시각에만 등록</p>
                        </div>

                        <div className="research-field">
                            <label htmlFor="research-retries">최대 재시도 횟수</label>
                            <input
                                id="research-retries"
                                type="number"
                                min={0}
                                max={5}
                                step={1}
                                required
                                value={maxRetries}
                                onChange={(event) => setMaxRetries(event.target.value)}
                            />
                            <p className="research-field-hint">실패 시 자동 재시도 (0~5회)</p>
                        </div>
                    </div>

                    <PermissionModeSelector
                        value={permissionMode}
                        disabled={isSaving}
                        onChange={(nextMode) => {
                            setPermissionMode(nextMode)
                            setConfirmAutonomous(false)
                        }}
                    />

                    <WebSearchModeSelector
                        value={webSearchMode}
                        onChange={setWebSearchOverride}
                        roleDefault={roleDefaultSearchMode}
                        hasConfiguredProvider={searchDefaults.hasConfiguredProvider}
                        disabled={isSaving}
                    />

                    {permissionMode === 'C' && (
                        <label className="research-autonomous-confirm">
                            <input
                                type="checkbox"
                                required
                                checked={confirmAutonomous}
                                onChange={(event) => setConfirmAutonomous(event.target.checked)}
                            />
                            <span>이 예약의 매일 반복 실행에 권한 모드 C(자율형) 사용을 확인합니다.</span>
                        </label>
                    )}

                    <Button
                        type="submit"
                        variant="primary"
                        fullWidth
                        isLoading={isSaving}
                        disabled={!instruction.trim() || (permissionMode === 'C' && !confirmAutonomous)}
                    >
                        {isSaving ? '예약 저장 중…' : '정기 리서치 예약 등록'}
                    </Button>
                </fieldset>

                {feedback && (
                    <AlertBanner tone={feedback.error ? 'danger' : 'success'} compact>
                        {feedback.message}
                    </AlertBanner>
                )}
            </form>
        </Panel>
    )
}
