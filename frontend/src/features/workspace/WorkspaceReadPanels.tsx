import { useCallback } from 'react'

import { AlertBanner, Badge, Button } from '../../shared/ui'
import { readWorkspaceDiff, readWorkspaceFile, readWorkspaceTree, type WorkspaceDiff, type WorkspaceSnapshot } from './workspaceApi'
import { useWorkspaceRead, type WorkspaceRead } from './useWorkspaceRead'

/** 조회 중·실패 상태와 다시 요청할 수 있는 경우의 보조 동작 표시 */
export function WorkspaceReadStatus({
    state, loading, retry,
}: { state: WorkspaceRead<unknown>; loading: string; retry: () => void }) {
    if (state.status === 'loading') return <p className="workspace-note" role="status">{loading}</p>
    if (state.status !== 'error') return null
    return (
        <AlertBanner tone="warning" compact action={state.retryable && <Button size="sm" onClick={retry}>다시 시도</Button>}>
            {state.message}
        </AlertBanner>
    )
}

/** 스냅샷의 현재 디렉터리를 네이티브 버튼 목록으로 탐색 */
export function WorkspaceTreePanel({
    snapshot, directory, selectedFile, onDirectory, onFile,
}: {
    snapshot: WorkspaceSnapshot; directory: string; selectedFile: string | null
    onDirectory: (path: string) => void; onFile: (path: string) => void
}) {
    const load = useCallback((signal: AbortSignal) => readWorkspaceTree(snapshot, directory, signal), [snapshot, directory])
    const { state, retry } = useWorkspaceRead(load)
    if (state.status !== 'ready') return <WorkspaceReadStatus state={state} loading="파일 목록을 불러오는 중입니다." retry={retry} />
    if (!state.data.length) return <p className="workspace-note">표시할 파일이 없습니다.</p>
    return (
        <ul className="workspace-file-list" aria-label="현재 폴더의 항목">
            {state.data.map((entry) => {
                const folder = entry.kind === 'directory'
                const name = entry.path.slice(entry.path.lastIndexOf('/') + 1)
                return (
                    <li key={entry.path}>
                        <Button
                            variant="ghost" size="sm" className="workspace-file-entry"
                            aria-pressed={folder ? undefined : selectedFile === entry.path}
                            aria-label={folder ? `폴더 ${name}` : `파일 ${name}`}
                            onClick={() => folder ? onDirectory(entry.path) : onFile(entry.path)}
                        >
                            <span className="workspace-entry-type" aria-hidden="true">{folder ? '[폴더]' : '[파일]'}</span>
                            <span>{name}</span>
                        </Button>
                    </li>
                )
            })}
        </ul>
    )
}

/** 파일 본문은 코드 요소의 텍스트로만 렌더링하여 HTML 실행 방지 */
export function WorkspaceFilePanel({ snapshot, path }: { snapshot: WorkspaceSnapshot; path: string }) {
    const load = useCallback((signal: AbortSignal) => readWorkspaceFile(snapshot, path, signal), [snapshot, path])
    const { state, retry } = useWorkspaceRead(load)
    if (state.status !== 'ready') return <WorkspaceReadStatus state={state} loading="파일을 불러오는 중입니다." retry={retry} />
    if (state.data.length === 0) return <p className="workspace-note">빈 파일입니다.</p>
    return <pre className="workspace-code" tabIndex={0} aria-label="파일 본문"><code>{state.data}</code></pre>
}

const changeLabels: Record<WorkspaceDiff['change'], string> = {
    added: '추가', modified: '수정', deleted: '삭제', unchanged: '변경 없음',
}

/** unified diff의 파일 헤더·헝크와 실제 추가·삭제 줄을 구분 */
function diffLineTone(line: string): string | undefined {
    if (line.startsWith('+++ ') || line.startsWith('--- ') || line.startsWith('@@ ')) return 'workspace-diff-context'
    if (line.startsWith('+')) return 'workspace-diff-added'
    if (line.startsWith('-')) return 'workspace-diff-deleted'
    return undefined
}

/** 두 봉인본의 변경 유형과 줄 단위 diff를 읽기 전용으로 표시 */
export function WorkspaceDiffPanel({ snapshot, base, path }: { snapshot: WorkspaceSnapshot; base: WorkspaceSnapshot; path: string }) {
    const load = useCallback((signal: AbortSignal) => readWorkspaceDiff(snapshot, base, path, signal), [snapshot, base, path])
    const { state, retry } = useWorkspaceRead(load)
    if (state.status !== 'ready') return <WorkspaceReadStatus state={state} loading="변경 사항을 불러오는 중입니다." retry={retry} />
    const { change, patch } = state.data
    const rows = patch.split('\n')
    return (
        <>
            <Badge tone={change === 'added' ? 'success' : change === 'deleted' ? 'danger' : 'neutral'}>{changeLabels[change]}</Badge>
            {patch && (
                <pre className="workspace-code" tabIndex={0} aria-label="파일 변경 사항"><code>
                    {rows.map((line, index) => (
                        <span className={diffLineTone(line)} key={index}>{line}{index < rows.length - 1 ? '\n' : ''}</span>
                    ))}
                </code></pre>
            )}
        </>
    )
}
