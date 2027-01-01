import { useState } from 'react'

import type { RuntimeCapability, RuntimeMode } from '../settings/runtime/runtimeApi'
import { useRuntimeCatalog } from '../settings/runtime/useRuntimeCatalog'
import type { CommandRuntimeChoice } from './tasksApi'

interface RuntimeFormChoice {
    mode: RuntimeMode
    projectId: string
    profileId: string
    capability: RuntimeCapability
}

const defaultChoice: RuntimeFormChoice = { mode: 'legacy', projectId: '', profileId: '', capability: 'text' }

/** 현재 역할에서만 적용하는 런타임 선택과 서버 허용 범위 기반 제출 데이터 관리 */
export function useTaskRuntimeChoice(roleId: string | undefined) {
    const [override, setOverride] = useState<{ roleId: string | undefined; value: RuntimeFormChoice } | null>(null)
    const canSelect = !!roleId && roleId !== 'pm'
    const value = canSelect && override && override.roleId === roleId ? override.value : defaultChoice
    const { catalog, error, loading, refresh } = useRuntimeCatalog(canSelect && value.mode !== 'legacy', roleId)
    const projects = catalog?.projects ?? []
    const project = projects.find((entry) => entry.project_id === value.projectId)
    const allowedIds = project?.allowed_profiles ?? (value.projectId ? [] : ['existing-api'])
    const profiles = catalog?.profiles.filter((profile) => allowedIds.includes(profile.profile_id)) ?? []
    const selectedId = value.mode === 'automatic' ? project?.automatic[value.capability] : value.profileId
    const profile = profiles.find((entry) => entry.profile_id === selectedId)

    // null은 선택을 더 입력해야 하고 undefined는 기존 명령 페이로드 사용
    let request: CommandRuntimeChoice | null | undefined
    if (value.mode !== 'legacy') {
        request = profile?.ready ? {
            projectId: project?.project_id,
            runtime: {
                mode: value.mode,
                capability: profile.capability,
                ...(value.mode === 'manual' ? { profile_id: profile.profile_id } : {}),
            },
        } : null
    }

    /** 프로젝트·방식 변경 시 이전 프로필 선택 제거 */
    function update(next: Partial<RuntimeFormChoice>) {
        if (value.mode === 'legacy' && next.mode && next.mode !== 'legacy') refresh()
        setOverride({ roleId, value: { ...value, ...next } })
    }

    return { canSelect, value, projects, project, profiles, profile, error, loading, refresh, request, update }
}
