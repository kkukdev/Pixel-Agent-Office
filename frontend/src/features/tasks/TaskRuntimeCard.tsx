import { AlertBanner, Badge, Panel } from '../../shared/ui'
import {
    describeQuotaReset, describeRuntimeError, runtimeLabels, type TaskRuntimeStatus,
} from '../settings/runtime/runtimeApi'

const modeLabels: Record<TaskRuntimeStatus['mode'], string> = {
    legacy: '기존 역할 모델 설정',
    manual: '사용자가 프로필 직접 선택',
    automatic: '프로젝트의 기능별 규칙 적용',
}

const stateLabels: Record<TaskRuntimeStatus['status'], string> = {
    queued: '대기',
    reserved: '실행 준비 중',
    running: '실행 중',
    completed: '완료',
    failed: '실패',
    cancelled: '중단',
    timed_out: '시간 초과',
}

/** 작업에 확정된 런타임과 선택 근거, 정규화된 실행 실패 및 한도 갱신 일정 표시 */
export function TaskRuntimeCard({ runtime }: { runtime: TaskRuntimeStatus }) {
    const reset = runtime.error_code === 'subscription_limit' ? describeQuotaReset(runtime.quota_reset_at) : null
    return (
        <Panel
            title="실행 런타임"
            subtitle={modeLabels[runtime.mode]}
            actions={<Badge>{stateLabels[runtime.status]}</Badge>}
        >
            <div className="task-instruction">
                <strong>{runtime.profile_id}</strong> · {runtimeLabels[runtime.runtime]}
            </div>
            {runtime.error_code && (
                <AlertBanner tone="warning" compact>
                    {describeRuntimeError(runtime.runtime, runtime.error_code)}
                    {reset && <><br />{reset}</>}
                </AlertBanner>
            )}
        </Panel>
    )
}
