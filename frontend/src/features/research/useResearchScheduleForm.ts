import { useEffect, useRef, useState } from 'react'

import { getErrorMessage } from '../../shared/api/apiClient'
import { useWebSearchDefaults, type WebSearchMode } from '../tasks/webSearchMode'
import {
    createResearchSchedule,
    type PermissionMode,
    type ResearchTimeMode,
} from './researchScheduleApi'
import { computeLeadStartPreview } from './researchTimeFormat'


/**
 * 정기 리서치 예약 등록 폼 입력, 시간 미리보기, 중복 제출 방지 및 저장 피드백 관리 훅
 *
 * @param onRegistered 예약 등록 성공 시 생성된 예약 ID를 전달할 콜백
 * @returns 폼 입력 상태, 변경 핸들러, 미리보기 및 등록 함수
 */
export function useResearchScheduleForm(onRegistered: (scheduleId: string) => void) {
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
    const leadStartPreview = timeMode === 'deliver_by'
        ? computeLeadStartPreview(localTime, leadMinutes)
        : null
    const canSubmit = Boolean(instruction.trim()) && (permissionMode !== 'C' || confirmAutonomous)

    useEffect(() => () => pending.current?.abort(), [])

    /** 권한 모드 변경 시 자율형 확인 체크 상태 초기화 */
    function changePermissionMode(nextMode: PermissionMode) {
        setPermissionMode(nextMode)
        setConfirmAutonomous(false)
    }

    /** 중복 제출을 차단하고 입력된 정기 리서치 예약 저장 요청 실행 */
    async function register() {
        if (pending.current || !canSubmit) return
        const controller = new AbortController()
        pending.current = controller
        setIsSaving(true)
        setFeedback(null)
        try {
            const result = await createResearchSchedule({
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

    return {
        instruction,
        setInstruction,
        timeMode,
        setTimeMode,
        localTime,
        setLocalTime,
        leadMinutes,
        setLeadMinutes,
        recoveryWindow,
        setRecoveryWindow,
        maxRetries,
        setMaxRetries,
        permissionMode,
        changePermissionMode,
        webSearchMode,
        setWebSearchOverride,
        roleDefaultSearchMode,
        hasConfiguredSearchProvider: searchDefaults.hasConfiguredProvider,
        confirmAutonomous,
        setConfirmAutonomous,
        leadStartPreview,
        canSubmit,
        isSaving,
        feedback,
        register,
    }
}
