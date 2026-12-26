import { useState } from 'react'

import { AlertBanner, Badge, Panel, Tabs, type TabOption } from '../../../shared/ui'
import { useModelSettings } from './useModelSettings'
import { useModelSettingsRequest } from './useModelSettingsRequest'
import { ProviderKeyCard } from './ProviderKeyCard'
import { RoleModelForm } from './RoleModelForm'
import { RoleParallelLimitCard, SchedulerLimitsPanel } from '../scheduler'
import { WebSearchSettingsPanel } from '../web-search'
import { RuntimeSettingsPanel } from '../runtime/RuntimeSettingsPanel'
import './ModelSettings.css'


type SettingsSubTab = 'providers' | 'roles' | 'limits' | 'search' | 'runtime'


/**
 * 공급자 API 키, 역할별 모델·한도, 전역·모델별 동시 실행 한도, 웹 검색 설정을 하위 탭으로 조합하는 컨테이너
 *
 * @returns 모델 설정 섹션 JSX 요소
 */
export function ModelSettings() {
    const [activeTab, setActiveTab] = useState<SettingsSubTab>('providers')
    const {
        settings, setSettings, roleId, setRoleId, loadError, catalogs, catalogFeedback,
        loadingCatalogs, fetchProviderCatalog, updateKeyStatus,
    } = useModelSettings()
    const keyRequest = useModelSettingsRequest()
    const roleRequest = useModelSettingsRequest()
    const schedulerRequest = useModelSettingsRequest()
    const roleLimitRequest = useModelSettingsRequest()
    const roleBusy = roleRequest.pending || roleLimitRequest.pending

    if (loadError) {
        return (
            <div className="model-settings-layout">
                <AlertBanner tone="danger" title="모델 설정을 불러오지 못했습니다">
                    {loadError}
                </AlertBanner>
            </div>
        )
    }

    if (!settings) {
        return (
            <div className="model-settings-layout">
                <p className="model-settings-loading" role="status">
                    공급자 및 역할별 모델 설정을 불러오는 중입니다.
                </p>
            </div>
        )
    }

    const configuredCount = settings.providers.filter((provider) => provider.key_configured).length
    const role = settings.roles.find((entry) => entry.role_id === roleId) ?? settings.roles[0] ?? null
    const subTabOptions: readonly TabOption<SettingsSubTab>[] = [
        {
            value: 'providers',
            label: '공급자 & API 키',
            badge: `${configuredCount}/${settings.providers.length}`,
            badgeTone: configuredCount === 0 ? 'warning' : 'default',
            controlsId: 'settings-tabpanel-providers',
        },
        {
            value: 'roles',
            label: '역할별 모델 & 한도',
            badge: settings.roles.length,
            controlsId: 'settings-tabpanel-roles',
        },
        {
            value: 'limits',
            label: '동시 실행 한도',
            badge: `전역 ${settings.max_concurrent_tasks}건`,
            controlsId: 'settings-tabpanel-limits',
        },
        {
            value: 'search',
            label: '웹 검색',
            controlsId: 'settings-tabpanel-search',
        },
        {
            value: 'runtime',
            label: '런타임',
            controlsId: 'settings-tabpanel-runtime',
        },
    ]

    return (
        <div className="model-settings-layout">
            <nav className="model-settings-subnav" aria-label="모델 설정 하위 메뉴">
                <Tabs
                    ariaLabel="모델 설정 섹션"
                    variant="underline"
                    options={subTabOptions}
                    value={activeTab}
                    onChange={setActiveTab}
                />
            </nav>

            {activeTab === 'providers' && (
                <div
                    id="settings-tabpanel-providers"
                    role="tabpanel"
                    aria-label="공급자 & API 키"
                    className="model-settings-tabpanel"
                >
                    <Panel
                        title="공급자 & API 키"
                        subtitle="외부 LLM 공급자 API 키를 검증·저장하고 사용 가능한 모델 후보 목록을 조회합니다."
                        actions={(
                            <Badge tone={configuredCount > 0 ? 'success' : 'warning'} dot mono>
                                연결됨 {configuredCount} / {settings.providers.length}
                            </Badge>
                        )}
                    >
                        <div className="provider-section-body">
                            <div className="provider-cards-grid">
                                {settings.providers.map((provider) => (
                                    <ProviderKeyCard
                                        key={provider.provider_id}
                                        provider={provider}
                                        catalogCount={catalogs[provider.provider_id]?.length ?? 0}
                                        isLoadingCatalog={loadingCatalogs.has(provider.provider_id)}
                                        disabled={keyRequest.pending}
                                        runRequest={keyRequest.run}
                                        onSaved={(configured) => updateKeyStatus(provider, configured)}
                                        onLoadCatalog={() => void fetchProviderCatalog(provider)}
                                    />
                                ))}
                            </div>

                            {catalogFeedback && (
                                <AlertBanner tone={catalogFeedback.error ? 'danger' : 'info'} compact>
                                    {catalogFeedback.text}
                                </AlertBanner>
                            )}
                        </div>
                    </Panel>
                </div>
            )}

            {activeTab === 'roles' && (
                <div
                    id="settings-tabpanel-roles"
                    role="tabpanel"
                    aria-label="역할별 모델 & 한도"
                    className="model-settings-tabpanel"
                >
                    <Panel
                        title="역할별 모델 & 동시 실행 한도"
                        subtitle="에이전트 역할마다 동시 실행 한도(0~배정 좌석 수)와 주·예비 모델, 최대 출력 토큰을 지정합니다."
                        actions={(
                            <Badge tone="brand" mono>
                                오피스 전역 최대 {settings.max_concurrent_tasks}건
                            </Badge>
                        )}
                    >
                        <div className="role-section-body">
                            <div className="role-selector-grid" role="group" aria-label="에이전트 역할 선택">
                                {settings.roles.map((entry) => {
                                    const selected = entry.role_id === role?.role_id
                                    const maxTokens = entry.models.primary.max_tokens
                                    return (
                                        <button
                                            key={entry.role_id}
                                            type="button"
                                            className="role-selector-card"
                                            aria-pressed={selected}
                                            disabled={roleBusy}
                                            onClick={() => setRoleId(entry.role_id)}
                                        >
                                            <div className="role-selector-top">
                                                <Badge roleId={entry.role_id}>{entry.label}</Badge>
                                                <span className="role-selector-limit">
                                                    최대 {entry.max_parallel_runs}/{entry.seat_count}건{maxTokens ? ` · ${maxTokens.toLocaleString()}tok` : ''}
                                                </span>
                                            </div>
                                            <span
                                                className="role-selector-model"
                                                title={`${entry.models.primary.provider} · ${entry.models.primary.model_id}`}
                                            >
                                                {entry.models.primary.model_id || '모델 미지정'}
                                            </span>
                                        </button>
                                    )
                                })}
                            </div>

                            {role && (
                                <>
                                    <RoleParallelLimitCard
                                        key={`limit-${role.role_id}`}
                                        role={role}
                                        disabled={roleBusy}
                                        runRequest={roleLimitRequest.run}
                                        onSaved={(maxParallelRuns) => setSettings((current) => current && ({
                                            ...current,
                                            roles: current.roles.map((entry) => entry.role_id === role.role_id
                                                ? { ...entry, max_parallel_runs: maxParallelRuns }
                                                : entry),
                                        }))}
                                    />

                                    <RoleModelForm
                                        key={role.role_id}
                                        role={role}
                                        settings={settings}
                                        catalogs={catalogs}
                                        loadingCatalogs={loadingCatalogs}
                                        onRefreshCatalog={(provider) => void fetchProviderCatalog(provider)}
                                        disabled={roleRequest.pending}
                                        runRequest={roleRequest.run}
                                        onSaved={(models) => setSettings((current) => current && ({
                                            ...current,
                                            roles: current.roles.map((entry) => entry.role_id === role.role_id ? { ...entry, models } : entry),
                                        }))}
                                    />
                                </>
                            )}
                        </div>
                    </Panel>
                </div>
            )}

            {activeTab === 'limits' && (
                <div
                    id="settings-tabpanel-limits"
                    role="tabpanel"
                    aria-label="동시 실행 한도"
                    className="model-settings-tabpanel"
                >
                    <SchedulerLimitsPanel
                        settings={settings}
                        catalogs={catalogs}
                        disabled={schedulerRequest.pending}
                        runRequest={schedulerRequest.run}
                        onSaved={({ maxConcurrentTasks, providerModelLimits }) => setSettings((current) => current && ({
                            ...current,
                            max_concurrent_tasks: maxConcurrentTasks,
                            providers: current.providers.map((provider) => ({
                                ...provider,
                                model_max_parallel_runs: providerModelLimits[provider.provider_id] ?? {},
                            })),
                        }))}
                    />
                </div>
            )}

            {activeTab === 'search' && (
                <div
                    id="settings-tabpanel-search"
                    role="tabpanel"
                    aria-label="웹 검색"
                    className="model-settings-tabpanel"
                >
                    <WebSearchSettingsPanel />
                </div>
            )}
            {activeTab === 'runtime' && (
                <div id="settings-tabpanel-runtime" role="tabpanel" aria-label="런타임" className="model-settings-tabpanel">
                    <RuntimeSettingsPanel />
                </div>
            )}
        </div>
    )
}
