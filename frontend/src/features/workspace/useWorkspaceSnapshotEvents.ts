import { useEffect, useState } from 'react'

import { readWorkspaceEvent, workspaceEventsPath } from './workspaceApi'

/** Explorer 수명 동안 작업별 스트림을 열고 재연결된 체크섬 이벤트 중복 제거 */
export function useWorkspaceSnapshotEvents(projectId: string, taskId: string): string | null {
    const [latest, setLatest] = useState<string | null>(null)

    useEffect(() => {
        const source = new EventSource(workspaceEventsPath(projectId, taskId))
        const seen = new Set<string>()

        /** 수신한 작업 체크섬을 열린 Explorer에서 최초 한 번만 반영 */
        function onChange(event: Event) {
            if (!(event instanceof MessageEvent) || typeof event.data !== 'string') return
            const digest = readWorkspaceEvent(event, projectId, taskId)
            if (digest === null || seen.has(digest)) return
            seen.add(digest)
            setLatest(digest)
        }
        source.addEventListener('workspace_snapshot_changed', onChange)
        return () => {
            source.removeEventListener('workspace_snapshot_changed', onChange)
            source.close()
        }
    }, [projectId, taskId])

    return latest
}
