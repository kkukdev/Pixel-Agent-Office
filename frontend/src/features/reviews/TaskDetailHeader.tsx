import { Badge, Button, getTaskStatusTone } from '../../shared/ui'
import {
    ACTIVE_PULSE_STATUSES,
    formatTaskTimestamp,
    roleLabels,
    statusLabels,
    taskKindLabels,
} from '../tasks/taskStatusLabels'
import { extractResultSources } from '../tasks/resultSources'
import { formatWebSearchModeLabel } from '../tasks/webSearchMode'
import {
    formatSearchStopReasonLabel,
    formatSearchTraceSummary,
    resolveTaskHeading,
    type ReviewTask,
} from './reviewTaskValidation'


const PERMISSION_MODE_META: Record<string, { label: string; tone: 'neutral' | 'brand' | 'warning' }> = {
    A: { label: '모드 A · 승인형', tone: 'neutral' },
    B: { label: '모드 B · 반자율형', tone: 'brand' },
    C: { label: '모드 C · 자율형', tone: 'warning' },
}


export interface TaskDetailBreadcrumbProps {
    taskId: string
    parentTaskId: string
    onSelectTask: (taskId: string) => void
}


/**
 * 하위 작업과 부모 PM 작업 간 이동 브레드크럼 내비게이션
 *
 * @param props 현재 작업 ID, 부모 작업 ID 및 부모 이동 콜백
 * @returns 브레드크럼 `<nav>` JSX 요소
 */
export function TaskDetailBreadcrumb({
    taskId,
    parentTaskId,
    onSelectTask,
}: TaskDetailBreadcrumbProps) {
    return (
        <nav aria-label="작업 계층 이동" className="task-detail-breadcrumb">
            <Button
                variant="ghost"
                size="sm"
                onClick={() => onSelectTask(parentTaskId)}
            >
                ← 부모 작업 #{parentTaskId.slice(0, 8)}
            </Button>
            <span className="task-detail-breadcrumb-sep" aria-hidden="true">/</span>
            <span className="task-detail-breadcrumb-current">
                현재 하위 작업 #{taskId.slice(0, 8)}
            </span>
        </nav>
    )
}


export interface TaskDetailHeaderProps {
    task: ReviewTask
    isRefreshDisabled: boolean
    onRefresh: () => void
}


/**
 * 작업 상세 모달 상단 요약 헤더(역할·상태 배지, 제목, 메타데이터 그리드, 새로고침 버튼)
 *
 * @param props 작업 상세 데이터, 새로고침 비활성 여부 및 새로고침 콜백
 * @returns 작업 요약 헤더 JSX 요소
 */
export function TaskDetailHeader({
    task,
    isRefreshDisabled,
    onRefresh,
}: TaskDetailHeaderProps) {
    const effectiveRoleId = task.command?.role_id ?? task.role_id ?? null
    const roleLabel = effectiveRoleId ? (roleLabels[effectiveRoleId] ?? effectiveRoleId) : null
    const statusTone = getTaskStatusTone(task.status)
    const statusLabel = statusLabels[task.status] ?? task.status
    const permissionMeta = PERMISSION_MODE_META[task.permission_mode]
    const createdTimeLabel = formatTaskTimestamp(task.created_at)
    const taskKindLabel = task.task_kind ? taskKindLabels[task.task_kind] : null
    const routingLabel = task.command
        ? (task.command.routing_mode === 'orchestrated' ? 'PM 자동 계획' : '직접 역할 명령')
        : null
    const sourceCount = task.result_markdown ? extractResultSources(task.result_markdown).sources.length : 0
    const searchTrace = task.search_trace ?? null
    const searchTraceSummary = searchTrace ? formatSearchTraceSummary(searchTrace) : null
    const searchTraceTone = searchTrace?.status === 'searched'
        ? 'creative'
        : searchTrace?.status === 'failed'
            ? 'warning'
            : 'neutral'
    const webSearchBadgeTone = task.web_search_mode === 'on'
        ? 'creative'
        : task.web_search_mode === 'auto'
            ? 'brand'
            : 'neutral'

    return (
        <header className="task-detail-hero">
            <div className="task-detail-hero-top">
                <div className="task-detail-hero-badges">
                    {effectiveRoleId && roleLabel && (
                        <Badge roleId={effectiveRoleId}>{roleLabel}</Badge>
                    )}
                    {taskKindLabel && task.task_kind !== 'command' && (
                        <Badge tone="brand">{taskKindLabel}</Badge>
                    )}
                    {task.command?.routing_mode === 'orchestrated' && (
                        <Badge tone="creative">PM 자동 계획</Badge>
                    )}
                    <Badge
                        tone={statusTone}
                        dot
                        pulse={ACTIVE_PULSE_STATUSES.has(task.status)}
                        role="status"
                    >
                        {statusLabel}
                    </Badge>
                </div>
                <Button
                    variant="secondary"
                    size="sm"
                    onClick={onRefresh}
                    disabled={isRefreshDisabled}
                >
                    상태 새로고침
                </Button>
            </div>

            <h3 className="task-detail-hero-title">{resolveTaskHeading(task)}</h3>

            <dl className="task-detail-meta-grid">
                <div className="task-detail-meta-item">
                    <dt>권한 모드</dt>
                    <dd>
                        <Badge tone={permissionMeta?.tone ?? 'neutral'}>
                            {permissionMeta?.label ?? `모드 ${task.permission_mode}`}
                        </Badge>
                    </dd>
                </div>
                <div className="task-detail-meta-item">
                    <dt>웹 검색</dt>
                    <dd className="task-detail-search-meta">
                        <Badge tone={webSearchBadgeTone}>
                            {formatWebSearchModeLabel(task.web_search_mode)}
                        </Badge>
                        {searchTraceSummary ? (
                            <Badge
                                tone={searchTraceTone}
                                mono
                                title={searchTrace ? formatSearchStopReasonLabel(searchTrace.stop_reason) : undefined}
                            >
                                {searchTraceSummary}
                            </Badge>
                        ) : sourceCount > 0 && (
                            <Badge tone="creative" mono>출처 {sourceCount}건</Badge>
                        )}
                    </dd>
                </div>
                <div className="task-detail-meta-item">
                    <dt>우선순위</dt>
                    <dd className="task-detail-meta-mono">{task.priority}</dd>
                </div>
                {routingLabel && (
                    <div className="task-detail-meta-item">
                        <dt>실행 방식</dt>
                        <dd>{routingLabel}</dd>
                    </div>
                )}
                {createdTimeLabel && (
                    <div className="task-detail-meta-item">
                        <dt>등록 시각</dt>
                        <dd className="task-detail-meta-mono" title={task.created_at ?? undefined}>
                            {createdTimeLabel}
                        </dd>
                    </div>
                )}
                <div className="task-detail-meta-item">
                    <dt>작업 ID</dt>
                    <dd className="task-detail-meta-mono">{task.task_id}</dd>
                </div>
            </dl>
        </header>
    )
}
