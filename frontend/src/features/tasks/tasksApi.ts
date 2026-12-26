/** 작업 목록·요약·PM 계획 조회 및 역할 명령 등록 API 계약 모듈 */

import { requestJson, requestVoid } from '../../shared/api/apiClient'
import type { RuntimeCommandInput } from '../settings/runtime/runtimeApi'
import type { PermissionMode } from './PermissionModeSelector'
import type { SnapshotQaDecision } from './snapshotQa'
import { isValidTaskDetail, type TaskDetail } from './taskDetailValidation'
import type { TaskSummary } from './taskSummary'
import type { WebSearchMode } from './webSearchMode'


export const TASKS_API_PATH = '/api/tasks'
export const TASK_LIST_LIMIT = 20
export const TASK_SUMMARY_LIMIT = 100

export type TaskCommandRoutingMode = 'orchestrated' | 'direct'

export interface CommandRuntimeChoice {
    projectId?: string
    runtime: RuntimeCommandInput
}

export interface CreateTaskCommandInput {
    instruction: string
    roleId: string
    permissionMode: PermissionMode
    webSearchMode?: WebSearchMode
    runtimeChoice?: CommandRuntimeChoice
}

export interface CreateTaskCommandPayload {
    instruction: string
    role_id: string
    routing_mode: TaskCommandRoutingMode
    permission_mode: PermissionMode
    web_search_mode?: WebSearchMode
    project_id?: string
    runtime?: RuntimeCommandInput
}

export interface PlannedTask {
    task_id: string
    role_id: string
    instruction: string
    status: string
    depends_on: string[]
}


/** 지정 조회 건수 기준 최근 작업 목록 API 경로 구성 */
export function buildTaskListPath(limit: number): string {
    return `${TASKS_API_PATH}?limit=${limit}`
}

/** 지정 PM 부모 작업의 하위 계획 조회 API 경로 구성 */
export function buildTaskPlanPath(taskId: string): string {
    return `${TASKS_API_PATH}/${encodeURIComponent(taskId)}/plan`
}

/** 지정 작업 상세 조회 API 경로 구성 */
export function buildTaskDetailPath(taskId: string): string {
    return `${TASKS_API_PATH}/${encodeURIComponent(taskId)}`
}

/** 현재 검토 ID에 한정된 스냅샷 QA 승인·거절 요청 전달 */
export async function submitSnapshotQaDecision(
    taskId: string, reviewTaskId: string, decision: SnapshotQaDecision, signal: AbortSignal,
): Promise<void> {
    await requestVoid(`${buildTaskDetailPath(taskId)}/snapshot-qa/decision`, {
        method: 'POST', action: 'snapshot-qa-decide', jsonBody: { review_task_id: reviewTaskId, decision }, signal,
        fallbackMessage: 'QA 결정을 저장하지 못했습니다.',
    })
}

/** 역할 ID에 따른 라우팅 모드(PM 자동 계획 또는 직접 실행) 반환 */
export function resolveCommandRoutingMode(roleId: string): TaskCommandRoutingMode {
    return roleId === 'pm' ? 'orchestrated' : 'direct'
}

/** 역할 명령 등록 요청 JSON 본문 구성 */
export function buildTaskCommandPayload(input: CreateTaskCommandInput): CreateTaskCommandPayload {
    return {
        instruction: input.instruction,
        role_id: input.roleId,
        routing_mode: resolveCommandRoutingMode(input.roleId),
        permission_mode: input.permissionMode,
        ...(input.webSearchMode ? { web_search_mode: input.webSearchMode } : {}),
        ...(input.runtimeChoice?.projectId ? { project_id: input.runtimeChoice.projectId } : {}),
        ...(input.runtimeChoice ? { runtime: input.runtimeChoice.runtime } : {}),
    }
}

/**
 * 역할 명령 1건을 작업 큐에 등록하고 생성된 작업 ID 반환
 *
 * @param input 명령 본문, 대상 역할, 권한 모드 및 선택적 웹 검색 모드
 * @param signal 요청 취소용 AbortSignal
 * @returns 접수된 작업 UUID 문자열
 * @throws 응답에 유효한 `task_id`가 없거나 HTTP 오류가 발생한 경우 예외 발생
 */
export async function submitTaskCommand(
    input: CreateTaskCommandInput,
    signal: AbortSignal,
): Promise<string> {
    const payload = await requestJson<{ task_id?: unknown }>(`${TASKS_API_PATH}/commands`, {
        method: 'POST',
        action: 'task-command-create',
        jsonBody: buildTaskCommandPayload(input),
        expectedStatus: 202,
        signal,
        fallbackMessage: '명령을 등록하지 못했습니다.',
        statusMessages: {
            401: 'GitHub 계정을 다시 연결해 주세요.',
        },
    })
    if (typeof payload?.task_id !== 'string' || !payload.task_id) {
        throw new Error('접수된 작업 ID를 확인할 수 없습니다.')
    }
    return payload.task_id
}

/**
 * 지정 범위의 최근 작업 요약 목록 조회 및 배열 형식 검증
 *
 * @param limit 서버에서 조회할 최대 작업 건수
 * @param signal 요청 취소용 AbortSignal
 * @returns 검증된 작업 요약 배열
 */
export async function readTaskSummaries(limit: number, signal: AbortSignal): Promise<TaskSummary[]> {
    const payload = await requestJson<unknown>(buildTaskListPath(limit), {
        signal,
        fallbackMessage: '작업 요약 조회 실패',
    })
    if (!Array.isArray(payload)) {
        throw new Error('작업 요약 응답 형식 오류')
    }
    return payload as TaskSummary[]
}

/** PM 하위 계획 단계 응답 항목의 필수 필드 형식 검증 */
export function isValidPlannedTask(step: unknown): step is PlannedTask {
    if (typeof step !== 'object' || step === null) return false
    const candidate = step as Partial<PlannedTask>
    return (
        typeof candidate.task_id === 'string'
        && typeof candidate.role_id === 'string'
        && typeof candidate.instruction === 'string'
        && typeof candidate.status === 'string'
        && Array.isArray(candidate.depends_on)
        && candidate.depends_on.every((id) => typeof id === 'string')
    )
}

/**
 * 지정 작업 ID의 상세 정보 조회 및 런타임 스키마 검증
 *
 * @param taskId 조회할 작업 UUID
 * @param signal 요청 취소용 AbortSignal
 * @returns 검증된 작업 상세 객체
 */
export async function readTaskDetail(taskId: string, signal: AbortSignal): Promise<TaskDetail> {
    const payload = await requestJson<unknown>(buildTaskDetailPath(taskId), {
        signal,
        fallbackMessage: '작업 상태를 불러오지 못했습니다.',
        statusMessages: {
            401: 'GitHub 계정을 다시 연결해 주세요.',
            404: '작업을 찾을 수 없습니다.',
        },
    })
    if (!isValidTaskDetail(payload, taskId)) {
        throw new Error('작업 상세 응답 형식이 올바르지 않습니다.')
    }
    return payload
}

/**
 * 대기(`queued`) 상태 작업의 실행 우선순위 변경 요청
 *
 * @param taskId 대상 작업 UUID
 * @param priority 저장할 정수 우선순위 값
 * @param signal 요청 취소용 AbortSignal(선택)
 */
export function updateTaskPriority(
    taskId: string,
    priority: number,
    signal?: AbortSignal,
): Promise<void> {
    return requestVoid(`${buildTaskDetailPath(taskId)}/priority`, {
        method: 'PATCH',
        action: 'task-priority-update',
        jsonBody: { priority },
        expectedStatus: 204,
        signal,
        fallbackMessage: '우선순위를 저장하지 못했습니다.',
        statusMessages: {
            401: 'GitHub 계정을 다시 연결해 주세요.',
            404: '작업을 찾을 수 없습니다.',
            409: '대기 중인 작업만 우선순위를 변경할 수 있습니다.',
        },
    })
}
