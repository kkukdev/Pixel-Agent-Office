/** 승인된 스냅샷의 메타데이터·트리·텍스트·diff 조회와 응답 경계 검증 */

import { apiFetch, createApiError, requestJson } from '../../shared/api/apiClient'

export interface WorkspaceSnapshot {
    project_id: string
    task_id: string
    workspace_id: string
    base_sha: string
    content_sha256: string
}

export interface WorkspaceTreeEntry {
    path: string
    kind: 'directory' | 'file'
    size_bytes: number | null
}

export interface WorkspaceDiff {
    change: 'added' | 'modified' | 'deleted' | 'unchanged'
    patch: string
}

export const WORKSPACE_TASK_ID = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/

const errorMessages = {
    401: '다시 로그인한 뒤 작업공간을 열어 주세요.',
    403: '이 작업공간을 읽을 권한이 없습니다.',
    404: '봉인된 스냅샷이나 읽을 수 있는 경로를 찾을 수 없습니다.',
    409: '승인 또는 스냅샷 체크섬이 일치하지 않습니다.',
    413: '파일 또는 변경 사항이 읽기 크기 한도를 초과했습니다.',
    415: 'UTF-8 텍스트 파일만 표시할 수 있습니다.',
}

/** 프로젝트·작업 식별자의 URL 경로 범위 고정 */
function workspacePath(projectId: string, taskId: string): string {
    return `/api/projects/${encodeURIComponent(projectId)}/workspaces/${encodeURIComponent(taskId)}`
}

/** 프로젝트와 작업으로 제한된 메타데이터 스트림의 상대 URL 생성 */
export function workspaceEventsPath(projectId: string, taskId: string): string {
    return `${workspacePath(projectId, taskId)}/events`
}

/** 브라우저 커서와 같은 작업·체크섬을 가진 게시 알림만 수용 */
export function readWorkspaceEvent(event: MessageEvent<string>, projectId: string, taskId: string): string | null {
    try {
        const data: unknown = JSON.parse(event.data)
        if (!isRecord(data) || data.project_id !== projectId || data.task_id !== taskId
            || typeof data.content_sha256 !== 'string' || !/^[0-9a-f]{64}$/.test(data.content_sha256)
            || data.content_sha256 !== event.lastEventId) return null
        return data.content_sha256
    } catch {
        return null
    }
}

/** JSON 객체의 필드 검증에 사용할 레코드 형태 확인 */
function isRecord(value: unknown): value is Record<string, unknown> {
    return typeof value === 'object' && value !== null && !Array.isArray(value)
}

/** 요청한 프로젝트와 작업의 봉인 메타데이터인지 확인 */
function isSnapshot(value: unknown, projectId: string, taskId: string): value is WorkspaceSnapshot {
    return isRecord(value) && value.project_id === projectId && value.task_id === taskId
        && typeof value.workspace_id === 'string' && value.workspace_id.length > 0 && value.workspace_id.length <= 128
        && typeof value.base_sha === 'string' && /^[0-9a-f]{40}$/.test(value.base_sha)
        && typeof value.content_sha256 === 'string' && /^[0-9a-f]{64}$/.test(value.content_sha256)
}

/** 조회 중 선택된 체크섬·커밋·작업공간이 응답에도 유지되는지 확인 */
function matchesSnapshot(value: unknown, snapshot: WorkspaceSnapshot): boolean {
    return isSnapshot(value, snapshot.project_id, snapshot.task_id)
        && value.content_sha256 === snapshot.content_sha256 && value.workspace_id === snapshot.workspace_id
        && value.base_sha === snapshot.base_sha
}

/** 요청한 디렉터리의 즉시 하위 항목과 파일 크기 계약 검증 */
function isTreeEntry(value: unknown, prefix: string): value is WorkspaceTreeEntry {
    if (!isRecord(value) || typeof value.path !== 'string' || !value.path.startsWith(prefix)) return false
    const name = value.path.slice(prefix.length)
    if (!name || name === '.' || name === '..' || /[/\\]/.test(name) || value.path.length > 240
        || Array.from(name).some((char) => char.charCodeAt(0) < 32)) return false
    return value.kind === 'directory' ? value.size_bytes === null
        : value.kind === 'file' && typeof value.size_bytes === 'number' && Number.isSafeInteger(value.size_bytes)
            && value.size_bytes >= 0
}

/** 조회 대상과 선택한 체크섬·경로가 일치하지 않을 때 표시할 공통 오류 */
function invalidWorkspaceResponse(): Error {
    return new Error('요청한 작업공간과 서버 응답이 일치하지 않습니다.')
}

/** 대상 작업의 단일 봉인 스냅샷 조회 */
export async function readWorkspaceSnapshot(projectId: string, taskId: string, signal: AbortSignal): Promise<WorkspaceSnapshot | null> {
    const data = await requestJson(`${workspacePath(projectId, taskId)}/snapshots`, {
        signal, fallbackMessage: '스냅샷을 불러오지 못했습니다.', statusMessages: errorMessages,
    })
    if (Array.isArray(data) && data.length === 0) return null
    if (!Array.isArray(data) || data.length !== 1 || !isSnapshot(data[0], projectId, taskId)) throw invalidWorkspaceResponse()
    return data[0]
}

/** 선택한 스냅샷의 지정 디렉터리에서 즉시 하위 항목만 조회 */
export async function readWorkspaceTree(snapshot: WorkspaceSnapshot, path: string, signal: AbortSignal): Promise<WorkspaceTreeEntry[]> {
    const query = new URLSearchParams({ content_sha256: snapshot.content_sha256, path })
    const data = await requestJson(`${workspacePath(snapshot.project_id, snapshot.task_id)}/tree?${query}`, {
        signal, fallbackMessage: '파일 목록을 불러오지 못했습니다.', statusMessages: errorMessages,
    })
    const prefix = path ? `${path}/` : ''
    if (!isRecord(data) || !matchesSnapshot(data.snapshot, snapshot) || data.path !== path
        || !Array.isArray(data.entries) || !data.entries.every((entry) => isTreeEntry(entry, prefix))) throw invalidWorkspaceResponse()
    return data.entries
}

/** 선택한 스냅샷의 UTF-8 파일 본문 조회 */
export async function readWorkspaceFile(snapshot: WorkspaceSnapshot, path: string, signal: AbortSignal): Promise<string> {
    const query = new URLSearchParams({ content_sha256: snapshot.content_sha256, path })
    const data = await requestJson(`${workspacePath(snapshot.project_id, snapshot.task_id)}/file?${query}`, {
        signal, fallbackMessage: '파일을 불러오지 못했습니다.', statusMessages: errorMessages,
    })
    if (!isRecord(data) || !matchesSnapshot(data.snapshot, snapshot) || data.path !== path
        || typeof data.content !== 'string') throw invalidWorkspaceResponse()
    return data.content
}

/** 파일 보기와 같은 체크섬과 경로로 첨부 요청 및 응답 검증 */
export async function downloadWorkspaceFile(snapshot: WorkspaceSnapshot, path: string, signal: AbortSignal): Promise<Blob> {
    const query = new URLSearchParams({ content_sha256: snapshot.content_sha256, path })
    const response = await apiFetch(`${workspacePath(snapshot.project_id, snapshot.task_id)}/download?${query}`, { signal })
    if (!response.ok) throw await createApiError(response, '파일을 다운로드하지 못했습니다.', errorMessages)
    if (response.headers.get('Content-Type') !== 'application/octet-stream'
        || !response.headers.get('Content-Disposition')?.startsWith('attachment;')) throw invalidWorkspaceResponse()
    const file = await response.blob()
    if (file.size > 128 * 1024) throw invalidWorkspaceResponse()
    return file
}

/** 현재·기준 스냅샷의 같은 경로를 비교하고 두 체크섬을 다시 확인 */
export async function readWorkspaceDiff(snapshot: WorkspaceSnapshot, base: WorkspaceSnapshot, path: string, signal: AbortSignal): Promise<WorkspaceDiff> {
    const query = new URLSearchParams({
        content_sha256: snapshot.content_sha256, base_task_id: base.task_id, base_content_sha256: base.content_sha256, path,
    })
    const data = await requestJson(`${workspacePath(snapshot.project_id, snapshot.task_id)}/diff?${query}`, {
        signal, fallbackMessage: '변경 사항을 불러오지 못했습니다.', statusMessages: errorMessages,
    })
    if (!isRecord(data) || !matchesSnapshot(data.snapshot, snapshot) || !matchesSnapshot(data.base_snapshot, base)
        || data.path !== path || typeof data.patch !== 'string') throw invalidWorkspaceResponse()
    const { change, patch } = data
    if (change !== 'added' && change !== 'modified' && change !== 'deleted' && change !== 'unchanged') throw invalidWorkspaceResponse()
    return { change, patch }
}
