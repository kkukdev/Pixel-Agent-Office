import { AlertBanner, Badge, Button, Panel } from '../../../shared/ui'
import { describeRuntimeError, formatQuotaReset, runtimeLabels } from './runtimeApi'
import { useRuntimeCatalog } from './useRuntimeCatalog'
import './RuntimeSettingsPanel.css'

/** API 키 관리 경로와 유료 구독 CLI의 실행 가능 상태를 구분해 표시 */
export function RuntimeSettingsPanel() {
    const { catalog, error, loading, refresh } = useRuntimeCatalog(true)

    return (
        <Panel
            title="런타임 프로필"
            subtitle="API 키는 공급자 탭에서 관리합니다. CLI는 실행기에 로그인한 개인 유료 구독을 사용하며 추가 크레딧이 차단되어야 합니다."
            actions={<Button size="sm" onClick={refresh} disabled={loading}>상태 새로고침</Button>}
        >
            {loading && <p role="status">런타임 상태를 확인하는 중입니다.</p>}
            {error && <AlertBanner tone="danger">{error}</AlertBanner>}
            {catalog && (
                <ul className="runtime-profile-list">
                    {catalog.profiles.map((profile) => {
                        const resetAt = formatQuotaReset(profile.error_code, profile.quota_reset_at)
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
}
