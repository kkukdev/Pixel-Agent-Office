/** 같은 스냅샷의 보관 파일 목록과 첨부 다운로드 */

import { useEffect, useState } from 'react'

import { getErrorMessage } from '../../shared/api/apiClient'
import { AlertBanner, Button } from '../../shared/ui'
import { ArtifactAction } from './ArtifactAction'
import { downloadArtifact, listArtifacts, reportLabels, type Artifact, type ArtifactSelection } from './artifactApi'
import './ArtifactPanel.css'

/** 보관 목록을 펼친 뒤 조회하고 저장이 끝나면 목록 갱신 */
export function ArtifactPanel({ projectId, taskId, contentSha256, revision }: ArtifactSelection & { revision: number }) {
    const [open, setOpen] = useState(false)
    const [reload, setReload] = useState(0)
    const [files, setFiles] = useState<Artifact[] | null>(null)
    const [error, setError] = useState<string | null>(null)

    useEffect(() => {
        if (!open) return
        const controller = new AbortController()
        void listArtifacts({ projectId, taskId, contentSha256 }, controller.signal).then((items) => {
            if (!controller.signal.aborted) {
                setFiles(items)
                setError(null)
            }
        }).catch((error) => {
            if (!controller.signal.aborted) setError(getErrorMessage(error, '산출물을 불러오지 못했습니다.'))
        })
        return () => controller.abort()
    }, [open, projectId, taskId, contentSha256, revision, reload])

    /** 검증된 첨부만 파일로 저장하고 임시 브라우저 URL 회수 */
    async function save(file: Artifact, signal: AbortSignal) {
        const blob = await downloadArtifact({ projectId, taskId, contentSha256 }, file, signal)
        if (signal.aborted) return
        const url = URL.createObjectURL(blob)
        const anchor = document.createElement('a')
        anchor.href = url
        anchor.download = file.filename
        anchor.click()
        window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    }

    return <details className="workspace-artifacts" onToggle={(event) => setOpen(event.currentTarget.open)}>
        <summary>산출물</summary>
        {open && <>
            <Button size="sm" onClick={() => setReload((value) => value + 1)}>목록 새로고침</Button>
            {error ? <AlertBanner tone="warning" compact>{error}</AlertBanner> : !files ? <p role="status">산출물을 불러오는 중입니다.</p>
                : files.length === 0 ? <p>보관된 산출물이 없습니다.</p>
                    : <ul>
                        {files.map((file) => <li key={file.artifact_id}>
                            <strong>{file.source.kind === 'workspace_diff' ? file.source.path : 'Preview 실행 리포트'}</strong>
                            {file.source.kind === 'preview_report' && (
                                <span>{reportLabels[file.source.status]} · 실행 {file.source.run_id.slice(0, 8)}</span>
                            )}
                            <span>{file.size_bytes.toLocaleString()} B · 만료 {new Date(file.expires_at * 1000).toLocaleString()}</span>
                            <ArtifactAction label="다운로드" execute={(signal) => save(file, signal)} />
                        </li>)}
                    </ul>}
        </>}
    </details>
}
