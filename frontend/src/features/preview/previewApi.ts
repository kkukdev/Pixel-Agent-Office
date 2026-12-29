/** Workspace Preview 실행 API와 새 탭 주소 검증 */

import { requestJson } from '../../shared/api/apiClient'

export const previewLabels = {
    queued: '실행 대기', building: '빌드 중', checking: 'HTTP 응답 확인 중', ready: '열기 준비 완료',
    stopping: '정리 중', stopped: '중지됨', expired: '만료됨', build_failed: '빌드 실패', health_failed: 'HTTP 응답 실패',
}

interface PreviewSelection {
    project_id: string
    task_id: string
    content_sha256: string
}

export interface PreviewRun {
    run_id: string
    content_sha256: string
    status: keyof typeof previewLabels
    expires_at: number
}

export interface PreviewState {
    can_start: boolean
    run: PreviewRun | null
    open_url: string | null
}

const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/
const sha = /^[a-f0-9]{64}$/

/** 현재 상태 및 실행 변경 요청에 사용할 고정 작업 경로 */
function previewPath(selection: PreviewSelection): string {
    return `/api/projects/${encodeURIComponent(selection.project_id)}/workspaces/${encodeURIComponent(selection.task_id)}/preview`
}

/** 실행 응답이 요청한 프로젝트와 작업에 속하는지 확인 */
function isPreviewRun(data: unknown, selection: PreviewSelection): data is PreviewRun {
    return typeof data === 'object' && data !== null && 'run_id' in data && typeof data.run_id === 'string'
        && uuid.test(data.run_id) && 'task_id' in data && data.task_id === selection.task_id
        && 'project_id' in data && data.project_id === selection.project_id
        && 'content_sha256' in data && typeof data.content_sha256 === 'string' && sha.test(data.content_sha256)
        && 'status' in data && typeof data.status === 'string' && Object.hasOwn(previewLabels, data.status)
        && 'expires_at' in data && Number.isSafeInteger(data.expires_at)
}

/** 같은 스냅샷의 준비된 실행을 가리키는 별도 HTTPS 주소만 반환 */
function previewUrl(value: unknown, run: PreviewRun | null, selection: PreviewSelection): string | null {
    if (typeof value !== 'string' || !run || run.status !== 'ready' || run.content_sha256 !== selection.content_sha256
        || run.expires_at <= Date.now() / 1000) return null
    const url = URL.parse(value)
    if (!url || url.protocol !== 'https:' || url.hostname === window.location.hostname
        || !url.hostname.startsWith(`${run.run_id}.`) || url.pathname !== '/' || url.username
        || url.password || url.port || url.search || url.hash) return null
    return url.href
}

/** 선택된 스냅샷과 작업의 상태·새 탭 주소 조회 */
export async function readPreview(selection: PreviewSelection, signal: AbortSignal): Promise<PreviewState> {
    const query = new URLSearchParams({ content_sha256: selection.content_sha256 })
    const data = await requestJson(`${previewPath(selection)}?${query}`, {
        signal, fallbackMessage: 'Preview 상태를 확인하지 못했습니다.',
    })
    if (typeof data !== 'object' || data === null || !('can_start' in data) || typeof data.can_start !== 'boolean'
        || !('run' in data) || (data.run !== null && !isPreviewRun(data.run, selection)) || !('open_url' in data)) {
        throw new Error('Preview 상태 응답을 확인해 주세요.')
    }
    return { can_start: data.can_start, run: data.run, open_url: previewUrl(data.open_url, data.run, selection) }
}

/** 스냅샷을 고정해 실행하거나 지정된 기존 실행의 재빌드·중지 요청 */
export async function changePreview(
    selection: PreviewSelection, action: 'start' | 'stop' | 'rebuild', run: PreviewRun | null, signal: AbortSignal,
): Promise<void> {
    const path = `${previewPath(selection)}/runs`
    const url = action === 'stop' && run ? `${path}/${run.run_id}/stop`
        : action === 'rebuild' && run ? `${path}?previous_run_id=${run.run_id}` : path
    await requestJson(url, {
        method: 'POST', action: `preview-${action}`, signal, fallbackMessage: 'Preview 요청을 처리하지 못했습니다.',
        jsonBody: action === 'stop' ? undefined : { profile: 'vite-static-v1', content_sha256: selection.content_sha256 },
    })
}
