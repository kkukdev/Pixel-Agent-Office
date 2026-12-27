import { useState } from 'react'

import { AlertBanner, Badge, Button, Panel } from '../../../shared/ui'
import { useModelSettingsRequest } from '../model/useModelSettingsRequest'
import { RuntimeRunnerSettings } from './RuntimeRunnerSettings'
import { SubscriptionProfileForm } from './SubscriptionProfileForm'
import { describeRuntimeError, formatQuotaReset, runtimeLabels, subscriptionEffortLabel, subscriptionModelLabel } from './runtimeApi'
import { useRuntimeCatalog } from './useRuntimeCatalog'
import './RuntimeSettingsPanel.css'

/** 공급자 실행기 등록 설정과 기존 CLI 프로필 상태·모델 편집 조합 */
export function RuntimeSettingsPanel() {
    const { catalog, error, loading, refresh, replaceProfile } = useRuntimeCatalog(true)
    const [editing, setEditing] = useState<string | null>(null)
    const { pending, run } = useModelSettingsRequest()

    const profiles = (
        <Panel
            title="런타임 프로필"
            subtitle="API 키는 공급자 탭에서 관리합니다. CLI는 실행기에 로그인한 개인 유료 구독을 사용하며 추가 크레딧이 차단되어야 합니다."
            actions={<Button size="sm" onClick={refresh} disabled={loading || pending}>상태 새로고침</Button>}
        >
            {loading && <p role="status">런타임 상태를 확인하는 중입니다.</p>}
            {error && <AlertBanner tone="danger">{error}</AlertBanner>}
            {catalog && (
                <ul className="runtime-profile-list">
                    {catalog.profiles.map((profile) => {
                        const resetAt = formatQuotaReset(profile.error_code, profile.quota_reset_at)
                        const provider = profile.runtime === 'codex_cli' ? 'codex' : profile.runtime === 'antigravity_cli' ? 'antigravity' : null
                        const options = provider ? profile[provider] : null
                        return (
                            <li key={profile.profile_id}>
                                <strong>{profile.profile_id}</strong>
                                <span>{runtimeLabels[profile.runtime]} · {profile.runtime === 'api' ? 'API 키' : '개인 계정 로그인'}</span>
                                <div>
                                    <Badge tone={profile.ready === true ? 'success' : profile.ready === false ? 'warning' : 'neutral'}>
                                        {profile.ready === null ? '공급자 & API 키 탭에서 확인' : profile.ready
                                            ? '실행 준비 완료' : describeRuntimeError(profile.runtime, profile.error_code)}
                                    </Badge>
                                </div>
                                {resetAt && <span>한도 갱신 예정 {resetAt}</span>}
                                {provider && (
                                    <>
                                        <div className="runtime-profile-actions">
                                            <span>{options
                                                ? subscriptionModelLabel(provider, options.model_id) + ' · ' + subscriptionEffortLabel(provider, options.effort)
                                                : '모델 미설정'}</span>
                                            <Button
                                                size="sm"
                                                type="button"
                                                variant="ghost"
                                                aria-expanded={editing === profile.profile_id}
                                                disabled={pending}
                                                onClick={() => setEditing(editing === profile.profile_id ? null : profile.profile_id)}
                                            >
                                                {editing === profile.profile_id ? '모델 설정 닫기' : '모델 설정 편집'}
                                            </Button>
                                        </div>
                                        {editing === profile.profile_id && (
                                            <SubscriptionProfileForm
                                                key={provider}
                                                provider={provider}
                                                profile={profile}
                                                saving={pending}
                                                runRequest={run}
                                                onSaved={replaceProfile}
                                            />
                                        )}
                                    </>
                                )}
                            </li>
                        )
                    })}
                    {catalog.profiles.every((profile) => profile.runtime === 'api') && (
                        <li>등록된 CLI 프로필이 없습니다.</li>
                    )}
                </ul>
            )}
        </Panel>
    )

    return (
        <>
            <RuntimeRunnerSettings
                saving={pending}
                runRequest={run}
                onAccountGuideOpened={() => setEditing(null)}
                onChanged={() => { setEditing(null); refresh() }}
            />
            {profiles}
        </>
    )
}
