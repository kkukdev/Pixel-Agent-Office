/** 승인된 봉인본의 산출물 목록·저장·다운로드 API */

import { apiFetch, createApiError, requestJson } from '../../shared/api/apiClient'

export interface ArtifactSelection {
    projectId: string
    taskId: string
    contentSha256: string
}

export const reportLabels = {
    ready: '준비 완료', stopped: '중지됨', expired: '만료됨', build_failed: '빌드 실패', health_failed: 'HTTP 확인 실패',
}

export interface Artifact {
    artifact_id: string
    filename: 'workspace.diff' | 'preview-report.json'
    sha256: string
    size_bytes: number
    expires_at: number
    source: {
        snapshot: { project_id: string; task_id: string; content_sha256: string }
    } & ({ kind: 'workspace_diff'; path: string }
        | { kind: 'preview_report'; status: keyof typeof reportLabels; run_id: string })
}

const uuid = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/
const sha = /^[a-f0-9]{64}$/
const MAX_FILE_BYTES = 1024 * 1024

/** 프로젝트와 작업으로 고정된 산출물 상대 경로 구성 */
function artifactPath(selection: ArtifactSelection): string {
    return `/api/projects/${encodeURIComponent(selection.projectId)}/workspaces/${encodeURIComponent(selection.taskId)}/artifacts`
}

/** 외부 응답은 선택된 소유권·형식·다운로드 크기를 확인한 뒤 표시 */
function isArtifact(value: unknown, selection: ArtifactSelection): value is Artifact {
    if (typeof value !== 'object' || value === null || !('artifact_id' in value) || typeof value.artifact_id !== 'string'
        || !uuid.test(value.artifact_id) || !('size_bytes' in value) || typeof value.size_bytes !== 'number'
        || !Number.isSafeInteger(value.size_bytes) || value.size_bytes < 0 || value.size_bytes > MAX_FILE_BYTES
        || !('expires_at' in value) || !Number.isSafeInteger(value.expires_at)
        || !('sha256' in value) || typeof value.sha256 !== 'string' || !sha.test(value.sha256)
        || !('source' in value) || typeof value.source !== 'object' || !value.source || !('snapshot' in value.source)
        || typeof value.source.snapshot !== 'object' || !value.source.snapshot || !('kind' in value.source)
        || !('filename' in value)) return false
    const { snapshot } = value.source
    if (!('project_id' in snapshot) || snapshot.project_id !== selection.projectId
        || !('task_id' in snapshot) || snapshot.task_id !== selection.taskId
        || !('content_sha256' in snapshot) || snapshot.content_sha256 !== selection.contentSha256) return false
    return value.source.kind === 'workspace_diff'
        ? value.filename === 'workspace.diff' && 'path' in value.source && typeof value.source.path === 'string' && value.source.path.length <= 240
        : value.source.kind === 'preview_report' && value.filename === 'preview-report.json'
            && 'status' in value.source && typeof value.source.status === 'string' && Object.hasOwn(reportLabels, value.source.status)
            && 'run_id' in value.source && typeof value.source.run_id === 'string' && uuid.test(value.source.run_id)
}

/** 같은 스냅샷에 보관된 파일 메타데이터 조회 */
export async function listArtifacts(selection: ArtifactSelection, signal: AbortSignal): Promise<Artifact[]> {
    const data = await requestJson(artifactPath(selection), { signal, fallbackMessage: '산출물을 불러오지 못했습니다.' })
    if (!Array.isArray(data) || data.length > 16) throw new Error('산출물 목록 응답을 확인해 주세요.')
    return data.filter((artifact) => isArtifact(artifact, selection))
}

/** 두 승인 스냅샷의 현재 파일 차이를 보관 */
export async function saveDiffArtifact(selection: ArtifactSelection, base: ArtifactSelection, path: string, signal: AbortSignal) {
    await requestJson(`${artifactPath(selection)}/diff`, {
        signal, method: 'POST', action: 'artifact-export-diff', fallbackMessage: '변경 사항을 보관하지 못했습니다.',
        jsonBody: { content_sha256: selection.contentSha256, base_task_id: base.taskId, base_content_sha256: base.contentSha256, path },
    })
}

/** 선택한 Preview 실행의 준비 또는 종료 결과를 보관 */
export async function savePreviewArtifact(selection: ArtifactSelection, runId: string, signal: AbortSignal) {
    await requestJson(`${artifactPath(selection)}/preview-report`, {
        signal, method: 'POST', action: 'artifact-export-preview-report', fallbackMessage: 'Preview 리포트를 보관하지 못했습니다.',
        jsonBody: { content_sha256: selection.contentSha256, run_id: runId },
    })
}

/** 서버의 첨부 응답을 기존 메타데이터의 체크섬·크기와 대조 */
export async function downloadArtifact(selection: ArtifactSelection, artifact: Artifact, signal: AbortSignal): Promise<Blob> {
    const response = await apiFetch(`${artifactPath(selection)}/${artifact.artifact_id}/download`, { signal })
    if (!response.ok) throw await createApiError(response, '산출물을 다운로드하지 못했습니다.', {
        404: '산출물이 만료되었거나 접근 권한이 없습니다.', 409: '보관 파일의 무결성을 확인할 수 없습니다.',
    })
    const hex = artifact.sha256.match(/../g) ?? []
    const digest = btoa(String.fromCharCode(...hex.map((pair) => Number.parseInt(pair, 16))))
    if (response.headers.get('Content-Type') !== 'application/octet-stream'
        || response.headers.get('Content-Disposition') !== `attachment; filename="${artifact.filename}"`
        || response.headers.get('Content-Digest') !== `sha-256=:${digest}:`
        || Number(response.headers.get('Content-Length')) !== artifact.size_bytes) throw new Error('첨부 파일 메타데이터가 일치하지 않습니다.')
    const data = await response.blob()
    if (data.size !== artifact.size_bytes) throw new Error('첨부 파일의 크기가 일치하지 않습니다.')
    return data
}
