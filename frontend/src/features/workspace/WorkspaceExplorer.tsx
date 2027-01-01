import { useCallback, useEffect, useId, useRef, useState, type SubmitEvent } from 'react'

import { AlertBanner, Badge, Button, Panel, Tabs } from '../../shared/ui'
import { ArtifactPanel } from '../artifacts'
import { PreviewControls } from '../preview'
import { readWorkspaceSnapshot, WORKSPACE_TASK_ID, type WorkspaceSnapshot } from './workspaceApi'
import { useWorkspaceRead } from './useWorkspaceRead'
import { useWorkspaceSnapshotEvents } from './useWorkspaceSnapshotEvents'
import { WorkspaceDiffPanel, WorkspaceFilePanel, WorkspaceReadStatus, WorkspaceTreePanel } from './WorkspaceReadPanels'
import './WorkspaceExplorer.css'

type TreeSide = 'current' | 'base'
type PreviewMode = 'file' | 'diff'

/** 작업 상세에서 Explorer를 열 때에만 스냅샷 조회 시작 */
export function WorkspaceExplorer({ projectId, taskId }: { projectId: string; taskId: string }) {
    const [open, setOpen] = useState(false)
    return (
        <details className="workspace-explorer" onToggle={(event) => setOpen(event.currentTarget.open)}>
            <summary>Workspace Explorer</summary>
            {open && <CurrentWorkspace key={`${projectId}/${taskId}`} projectId={projectId} taskId={taskId} />}
        </details>
    )
}

/** 작업에 봉인된 스냅샷을 조회하고 없거나 거절된 경우의 안내 표시 */
function CurrentWorkspace({ projectId, taskId }: { projectId: string; taskId: string }) {
    const [artifactRevision, setArtifactRevision] = useState(0)
    /** 보관 성공 뒤 열려 있는 산출물 목록 갱신 */
    const refreshArtifacts = useCallback(() => setArtifactRevision((value) => value + 1), [])
    const load = useCallback((signal: AbortSignal) => readWorkspaceSnapshot(projectId, taskId, signal), [projectId, taskId])
    const { state, retry } = useWorkspaceRead(load)
    const latest = useWorkspaceSnapshotEvents(projectId, taskId)
    const handled = useRef<string | null>(null)
    useEffect(() => {
        if (!latest || handled.current === latest || state.status === 'loading') return
        handled.current = latest
        // 봉인본이 없던 작업만 자동으로 다시 읽고 탐색 중인 체크섬은 사용자 선택까지 유지
        if ((state.status === 'error' && state.code === 404) || (state.status === 'ready' && !state.data)) retry()
    }, [latest, state, retry])

    if (state.status === 'error' && state.code === 404) {
        return <AlertBanner compact action={<Button size="sm" onClick={retry}>다시 확인</Button>}>{state.message}</AlertBanner>
    }
    if (state.status !== 'ready') return <WorkspaceReadStatus state={state} loading="스냅샷을 불러오는 중입니다." retry={retry} />
    if (!state.data) return <p className="workspace-note">이 작업에 봉인된 스냅샷이 없습니다.</p>
    return (
        <>
            {latest && latest !== state.data.content_sha256 && (
                <AlertBanner compact action={<Button size="sm" onClick={retry}>새 스냅샷 열기</Button>}>
                    새 스냅샷이 있습니다. 현재 탐색은 선택한 스냅샷에 고정되어 있습니다.
                </AlertBanner>
            )}
            <PreviewControls key={`preview/${state.data.content_sha256}`} projectId={projectId} taskId={taskId}
                contentSha256={state.data.content_sha256} onArtifactSaved={refreshArtifacts} />
            <ArtifactPanel key={`artifacts/${state.data.content_sha256}`} projectId={projectId} taskId={taskId}
                contentSha256={state.data.content_sha256} revision={artifactRevision} />
            <WorkspaceBrowser snapshot={state.data} onArtifactSaved={refreshArtifacts} />
        </>
    )
}

/** 대상 작업 ID를 명시적으로 제출하고 현재 작업의 재지정 방지 */
function WorkspaceCompareForm({ taskId, baseTaskId, onCompare }: {
    taskId: string; baseTaskId: string | null; onCompare: (id: string | null) => void
}) {
    const id = useId()
    const [input, setInput] = useState('')
    const [error, setError] = useState<string | null>(null)

    /** 작업 상세에서 복사한 UUID를 같은 프로젝트의 비교 후보로 전달 */
    function submit(event: SubmitEvent<HTMLFormElement>) {
        event.preventDefault()
        const candidate = input.trim().toLowerCase()
        if (!WORKSPACE_TASK_ID.test(candidate) || candidate === taskId) {
            setError(candidate === taskId ? '현재 작업과 다른 작업 ID를 입력해 주세요.' : '비교할 작업의 전체 ID를 입력해 주세요.')
            return
        }
        setError(null)
        onCompare(candidate)
    }

    return (
        <form className="workspace-compare" onSubmit={submit}>
            <label htmlFor={id}>비교 작업 ID</label>
            <div className="workspace-compare-row">
                <input id={id} value={input} onChange={(event) => { setInput(event.target.value); setError(null) }}
                    maxLength={64} spellCheck={false} autoComplete="off" aria-invalid={Boolean(error)}
                    aria-describedby={error ? `${id}-error` : undefined} />
                <Button size="sm" type="submit">비교 대상 불러오기</Button>
                {baseTaskId && <Button size="sm" onClick={() => { onCompare(null); setInput(''); setError(null) }}>비교 해제</Button>}
            </div>
            {error && <p className="workspace-note" id={`${id}-error`} role="alert">{error}</p>}
        </form>
    )
}

/** 현재·기준 스냅샷과 탐색 중인 폴더·파일·미리보기 조합 관리 */
function WorkspaceBrowser({ snapshot, onArtifactSaved }: { snapshot: WorkspaceSnapshot; onArtifactSaved: () => void }) {
    const { project_id: projectId, task_id: taskId, workspace_id: workspaceId } = snapshot
    const [baseTaskId, setBaseTaskId] = useState<string | null>(null)
    const [treeSide, setTreeSide] = useState<TreeSide>('current')
    const [mode, setMode] = useState<PreviewMode>('file')
    const [directory, setDirectory] = useState('')
    const [file, setFile] = useState<string | null>(null)
    const treeHeading = useRef<HTMLHeadingElement>(null)
    const previewHeading = useRef<HTMLHeadingElement>(null)
    const previewId = useId()

    const loadBase = useCallback(async (signal: AbortSignal) => {
        if (!baseTaskId) return null
        const found = await readWorkspaceSnapshot(projectId, baseTaskId, signal)
        if (found && found.workspace_id !== workspaceId) throw new Error('같은 작업공간의 스냅샷만 비교할 수 있습니다.')
        return found
    }, [baseTaskId, projectId, workspaceId])
    const comparison = useWorkspaceRead(baseTaskId ? loadBase : null)
    const base = comparison.state.status === 'ready' ? comparison.state.data : null
    const source = treeSide === 'base' ? base : snapshot
    const preview = base ? mode : 'file'

    /** 네이티브 버튼으로 폴더 전환 후 목록 제목으로 포커스 이동 */
    function openFolder(path: string) {
        setDirectory(path)
        setFile(null)
        treeHeading.current?.focus()
    }

    /** 파일 선택 후 스크롤 가능한 읽기 영역의 시작점으로 이동 */
    function openFile(path: string) {
        setFile(path)
        previewHeading.current?.focus()
    }

    /** 비교 참조 교체 시 이전 기준 파일을 지우고 현재 탐색 문맥 복원 */
    function selectComparison(id: string | null) {
        if (id === baseTaskId) {
            comparison.retry()
            return
        }
        setBaseTaskId(id)
        setMode('file')
        if (treeSide === 'base') {
            setDirectory('')
            setFile(null)
            setTreeSide('current')
        }
    }

    return (
        <div className="workspace-browser">
            <div className="workspace-versions">
                <Badge mono title={snapshot.base_sha}>현재 {snapshot.base_sha.slice(0, 12)}</Badge>
                {base && <Badge mono title={base.base_sha}>기준 {base.base_sha.slice(0, 12)}</Badge>}
            </div>
            <WorkspaceCompareForm taskId={taskId} baseTaskId={baseTaskId} onCompare={selectComparison} />
            <WorkspaceReadStatus state={comparison.state} loading="비교 스냅샷을 불러오는 중입니다." retry={comparison.retry} />
            {comparison.state.status === 'ready' && !base && <p className="workspace-note">비교할 스냅샷이 없습니다.</p>}

            <div className="workspace-browser-grid">
                <Panel variant="recessed" aria-label="스냅샷 파일 탐색" className="workspace-tree-panel">
                    <div className="workspace-tree-heading">
                        <h3 ref={treeHeading} tabIndex={-1}>{directory || '파일 목록'}</h3>
                        {directory && (
                            <Button size="sm" variant="ghost" onClick={() => openFolder(directory.split('/').slice(0, -1).join('/'))}>
                                상위 폴더
                            </Button>
                        )}
                    </div>
                    {baseTaskId && (
                        <div role="group" aria-label="파일 목록의 스냅샷" className="workspace-tree-sides">
                            {(['current', 'base'] as const).map((side) => (
                                <Button key={side} size="sm" variant="ghost" aria-pressed={treeSide === side}
                                    disabled={side === 'base' && !base} onClick={() => {
                                    if (side === treeSide) return
                                    setTreeSide(side)
                                    openFolder('')
                                }}>
                                    {side === 'current' ? '현재 파일' : '기준 파일'}
                                </Button>
                            ))}
                        </div>
                    )}
                    {source && <WorkspaceTreePanel snapshot={source} directory={directory} selectedFile={file} onDirectory={openFolder} onFile={openFile} />}
                </Panel>

                <Panel variant="recessed" aria-label="스냅샷 파일 미리보기" className="workspace-preview-panel">
                    <h3 ref={previewHeading} tabIndex={-1}>{file ?? '미리보기'}</h3>
                    {base && <Tabs ariaLabel="파일 표시 방식" value={preview} onChange={setMode} options={[
                        { value: 'file', label: '파일', controlsId: previewId },
                        { value: 'diff', label: '변경 사항', controlsId: previewId },
                    ]} />}
                    <div className="workspace-preview-body" id={previewId} role={base ? 'tabpanel' : undefined}
                        aria-label={base ? preview === 'diff' ? '변경 사항' : '파일' : undefined}>
                        {!source ? null : !file ? <p className="workspace-note">목록에서 파일을 선택해 주세요.</p>
                            : preview === 'diff' && base ? <WorkspaceDiffPanel snapshot={snapshot} base={base} path={file}
                                onArtifactSaved={onArtifactSaved} />
                                : <WorkspaceFilePanel snapshot={source} path={file} />}
                    </div>
                </Panel>
            </div>
        </div>
    )
}
