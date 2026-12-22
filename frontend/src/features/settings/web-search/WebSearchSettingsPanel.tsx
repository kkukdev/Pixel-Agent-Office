import { AlertBanner, Badge, Panel } from '../../../shared/ui'
import { SearchProviderKeyCard } from './SearchProviderKeyCard'
import { useWebSearchSettings } from './useWebSearchSettings'
import { WebSearchPolicyForm } from './WebSearchPolicyForm'
import './WebSearchSettingsPanel.css'


/**
 * 웹 검색 공급자(Tavily·Brave) API 키 관리, 테스트 검색 및 역할별 기본 정책 설정 패널
 *
 * @returns 웹 검색 설정 패널 JSX 요소
 */
export function WebSearchSettingsPanel() {
    const {
        snapshot,
        loadError,
        draft,
        validation,
        busy,
        runRequest,
        savingPolicy,
        policyFeedback,
        handleProviderKeySaved,
        updatePolicy,
        setExtractCharsPerUrl,
        setMaxRounds,
        setRoleDefault,
        savePolicy,
    } = useWebSearchSettings()

    const configuredCount = snapshot?.providers.filter((provider) => provider.key_configured).length ?? 0

    return (
        <Panel
            title="웹 검색 공급자 & 역할별 기본 정책"
            subtitle="모든 LLM 모델에서 최신 웹 정보를 검색·인용할 수 있도록 Tavily·Brave API 키와 역할별 기본 검색 모드를 설정합니다."
            actions={snapshot ? (
                <Badge tone={configuredCount > 0 ? 'success' : 'neutral'} dot mono>
                    연결됨 {configuredCount} / {snapshot.providers.length}
                </Badge>
            ) : undefined}
        >
            {loadError ? (
                <AlertBanner tone="danger" compact>{loadError}</AlertBanner>
            ) : !snapshot ? (
                <p className="model-settings-loading" role="status">
                    웹 검색 설정을 불러오는 중입니다.
                </p>
            ) : (
                <div className="web-search-settings-body">
                    <div className="provider-cards-grid">
                        {snapshot.providers.map((provider) => (
                            <SearchProviderKeyCard
                                key={provider.provider_id}
                                provider={provider}
                                disabled={busy}
                                runRequest={runRequest}
                                onSaved={(configured) => handleProviderKeySaved(provider.provider_id, configured)}
                            />
                        ))}
                    </div>

                    <WebSearchPolicyForm
                        roles={snapshot.roles}
                        draft={draft}
                        validation={validation}
                        disabled={busy}
                        savingPolicy={savingPolicy}
                        feedback={policyFeedback}
                        onUpdatePolicy={updatePolicy}
                        onChangeExtractCharsPerUrl={setExtractCharsPerUrl}
                        onChangeMaxRounds={setMaxRounds}
                        onChangeRoleDefault={setRoleDefault}
                        onSubmit={() => void savePolicy()}
                    />
                </div>
            )}
        </Panel>
    )
}
