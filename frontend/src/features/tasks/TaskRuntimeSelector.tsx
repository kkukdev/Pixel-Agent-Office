import { useId } from 'react'

import { AlertBanner, Button } from '../../shared/ui'
import {
    describeRuntimeError, formatQuotaReset, runtimeLabels, type RuntimeCapability, type RuntimeMode,
} from '../settings/runtime/runtimeApi'
import type { useTaskRuntimeChoice } from './useTaskRuntimeChoice'
import './TaskRuntimeSelector.css'

const capabilityLabels = { text: '텍스트 처리', workspace_read: '승인된 작업 공간 읽기' }

/** 직접 역할 명령의 실행 방식, 프로젝트 규칙 및 선택한 실행기의 상태 표시 */
export function TaskRuntimeSelector({ selection, disabled }: {
    selection: ReturnType<typeof useTaskRuntimeChoice>
    disabled: boolean
}) {
    const id = useId()
    const { value, projects, project, profiles, profile, error, loading, refresh, update } = selection
    if (!selection.canSelect) return null
    const automatic = value.mode === 'automatic'
    const resetAt = profile && formatQuotaReset(profile.error_code, profile.quota_reset_at)

    return (
        <fieldset className="task-runtime-selector" disabled={disabled}>
            <legend>런타임</legend>
            <div>
                <label htmlFor={id + '-mode'}>실행 방식</label>
                <select
                    id={id + '-mode'}
                    value={value.mode}
                    onChange={(event) => update({ mode: event.target.value as RuntimeMode, projectId: '', profileId: '' })}
                >
                    <option value="legacy">기본 API</option>
                    <option value="automatic">프로젝트 규칙으로 자동 선택</option>
                    <option value="manual">프로필 직접 선택</option>
                </select>
            </div>
            {value.mode !== 'legacy' && (
                <>
                    {loading && <p role="status">런타임을 확인하는 중입니다.</p>}
                    {error && <AlertBanner tone="danger" compact>{error}</AlertBanner>}
                    {!loading && !error && (
                        <>
                            <div>
                                <label htmlFor={id + '-project'}>프로젝트</label>
                                <select
                                    id={id + '-project'}
                                    value={value.projectId}
                                    onChange={(event) => update({ projectId: event.target.value, profileId: '' })}
                                >
                                    <option value="">{automatic ? '프로젝트 선택' : '프로젝트 미지정'}</option>
                                    {projects.filter((entry) => !automatic || Object.keys(entry.automatic).length > 0).map((entry) => (
                                        <option key={entry.project_id} value={entry.project_id}>{entry.project_id}</option>
                                    ))}
                                </select>
                            </div>
                            {automatic ? (
                                <div>
                                    <label htmlFor={id + '-capability'}>작업에 필요한 기능</label>
                                    <select
                                        id={id + '-capability'}
                                        disabled={!project}
                                        value={value.capability}
                                        onChange={(event) => update({ capability: event.target.value as RuntimeCapability })}
                                    >
                                        <option value="text">{capabilityLabels.text}</option>
                                        <option value="workspace_read">{capabilityLabels.workspace_read}</option>
                                    </select>
                                    {project && !profile && <p>이 기능에 등록된 자동 선택 규칙이 없습니다.</p>}
                                </div>
                            ) : (
                                <div>
                                    <label htmlFor={id + '-profile'}>실행 프로필</label>
                                    <select
                                        id={id + '-profile'}
                                        value={value.profileId}
                                        onChange={(event) => update({ profileId: event.target.value })}
                                    >
                                        <option value="">프로필 선택</option>
                                        {profiles.map((entry) => (
                                            <option key={entry.profile_id} value={entry.profile_id}>
                                                {entry.profile_id} · {runtimeLabels[entry.runtime]}
                                            </option>
                                        ))}
                                    </select>
                                </div>
                            )}
                            {profile && (
                                <p role="status">
                                    {profile.profile_id} · {profile.ready
                                        ? capabilityLabels[profile.capability] : describeRuntimeError(profile.runtime, profile.error_code)}
                                    {resetAt && <><br />한도 갱신 예정 {resetAt}</>}
                                </p>
                            )}
                        </>
                    )}
                    {(error || profile?.ready === false) && <Button size="sm" onClick={refresh}>상태 새로고침</Button>}
                </>
            )}
        </fieldset>
    )
}
