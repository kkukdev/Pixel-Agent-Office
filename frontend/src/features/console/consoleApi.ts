/** Preview 콘솔 배치의 데이터·커서 검증과 제한된 재생 */

export interface ConsoleSelection {
    projectId: string
    taskId: string
    contentSha256: string
    runId: string
}

export const statusLabels = {
    queued: '실행 대기', building: '정적 빌드 시작', checking: '빌드 완료 · HTTP 확인 시작',
    ready: 'HTTP 준비 확인', stopping: '컨테이너 정리 중', stopped: '중지 완료',
    expired: '실행 만료', build_failed: '빌드 실패', health_failed: 'HTTP 확인 실패',
}

export const diagnosticLabels = {
    isolation: '컨테이너 격리 조건 불일치', input: '봉인본 또는 빌드 승인 검증 실패',
    vite: '고정 Vite 빌드 오류', build_timeout: '빌드 시간 초과', output: '정적 산출물 검사 실패',
    container_start: '컨테이너 시작 실패', container_exit: '컨테이너 종료',
    identity: '실행 또는 산출물 식별자 불일치', http_timeout: '내부 HTTP 확인 시간 초과',
    http_unavailable: '내부 HTTP 응답을 확인할 수 없음',
}

export const checkLabels = { pending: '확인 중', passed: '통과', failed: '실패', not_run: '미실행' }
export const MAX_CONSOLE_ENTRIES = 64

export interface ConsoleEntry {
    seq: number
    status: keyof typeof statusLabels
    diagnostic: keyof typeof diagnosticLabels | null
    observed_at: number
}

interface ConsoleBatch {
    events: ConsoleEntry[]
    build: keyof typeof checkLabels
    http: keyof typeof checkLabels
}

/** 선택한 실행에 한정된 SSE 요청 경로 */
export function consolePath(selection: ConsoleSelection): string {
    const query = new URLSearchParams({ content_sha256: selection.contentSha256 })
    return `/api/projects/${encodeURIComponent(selection.projectId)}/workspaces/${encodeURIComponent(selection.taskId)}/preview/runs/${encodeURIComponent(selection.runId)}/console?${query}`
}

/** 외부 문자열을 콘솔 문구로 받지 않고 고정 코드와 순서만 허용 */
function isEntry(value: unknown): value is ConsoleEntry {
    return typeof value === 'object' && value !== null && 'seq' in value && typeof value.seq === 'number'
        && Number.isSafeInteger(value.seq) && value.seq > 0 && 'observed_at' in value && typeof value.observed_at === 'number'
        && Number.isSafeInteger(value.observed_at) && value.observed_at >= 0 && value.observed_at <= 8.64e12
        && 'status' in value && typeof value.status === 'string' && Object.hasOwn(statusLabels, value.status)
        && 'diagnostic' in value && (value.diagnostic === null
            || (typeof value.diagnostic === 'string' && Object.hasOwn(diagnosticLabels, value.diagnostic)))
}

/** 같은 실행·스냅샷의 증가하는 이벤트와 브라우저 재연결 커서를 대조 */
export function readConsoleBatch(event: MessageEvent<string>, selection: ConsoleSelection): ConsoleBatch | null {
    try {
        const data: unknown = JSON.parse(event.data)
        if (typeof data !== 'object' || !data || !('run' in data) || typeof data.run !== 'object' || !data.run) return null
        const run = data.run
        if (!('run_id' in run) || run.run_id !== selection.runId || !('project_id' in run) || run.project_id !== selection.projectId
            || !('task_id' in run) || run.task_id !== selection.taskId || !('content_sha256' in run) || run.content_sha256 !== selection.contentSha256
            || !('events' in data) || !Array.isArray(data.events) || data.events.length < 1 || data.events.length > 16
            || !data.events.every(isEntry) || !('build' in data) || typeof data.build !== 'string' || !Object.hasOwn(checkLabels, data.build)
            || !('http' in data) || typeof data.http !== 'string' || !Object.hasOwn(checkLabels, data.http)) return null
        const events = data.events
        if (events.some((item, index) => index > 0 && item.seq <= events[index - 1].seq)
            || String(events.at(-1)?.seq) !== event.lastEventId) return null
        return { events, build: data.build as keyof typeof checkLabels, http: data.http as keyof typeof checkLabels }
    } catch {
        return null
    }
}

/** 재연결 때 이미 표시된 배치를 건너뛰고 기존 로그의 마지막 64줄 유지 */
export function mergeConsoleEntries(previous: ConsoleEntry[], incoming: ConsoleEntry[]): ConsoleEntry[] {
    const cursor = previous.at(-1)?.seq ?? 0
    return [...previous, ...incoming.filter((entry) => entry.seq > cursor)].slice(-MAX_CONSOLE_ENTRIES)
}
