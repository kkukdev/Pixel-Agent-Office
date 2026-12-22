import { useId } from 'react'

import { AlertBanner, Badge, Button, ConfirmDialog } from '../../../shared/ui'
import type { RunModelSettingsRequest } from '../model/useModelSettingsRequest'
import { useSearchProviderKey } from './useSearchProviderKey'
import type { SearchProviderInfo } from './webSearchValidation'


export interface SearchProviderKeyCardProps {
    provider: SearchProviderInfo
    disabled: boolean
    runRequest: RunModelSettingsRequest
    onSaved: (configured: boolean) => void
}


/**
 * 개별 웹 검색 공급자(Tavily·Brave) API 키 등록·삭제 및 테스트 검색 카드
 *
 * @param props 공급자 상태, 비활성 여부 및 저장 완료 콜백
 * @returns 웹 검색 공급자 카드 JSX 요소
 */
export function SearchProviderKeyCard({
    provider,
    disabled,
    runRequest,
    onSaved,
}: SearchProviderKeyCardProps) {
    const inputId = useId()
    const {
        apiKey, setApiKey, pending, confirmDeleteOpen, setConfirmDeleteOpen,
        feedback, testResult, changeKey, runTestSearch,
    } = useSearchProviderKey(provider, disabled, runRequest, onSaved)

    return (
        <article
            className={`provider-card${provider.key_configured ? ' provider-card--configured' : ''}`}
            aria-label={`${provider.label} 웹 검색 공급자 설정`}
        >
            <header className="provider-card-header">
                <div className="provider-card-title-group">
                    <h3 className="provider-card-title">{provider.label}</h3>
                    <span className="provider-card-id">{provider.provider_id}</span>
                </div>
                <Badge tone={provider.key_configured ? 'success' : 'warning'} dot>
                    {provider.key_configured ? '키 설정됨' : '미설정'}
                </Badge>
            </header>

            <form
                className="provider-key-form"
                onSubmit={(event) => {
                    event.preventDefault()
                    void changeKey('PUT')
                }}
            >
                <div className="settings-field">
                    <label htmlFor={inputId}>
                        {provider.key_configured
                            ? `${provider.label} API 키 교체`
                            : `${provider.label} API 키 등록`}
                    </label>
                    <input
                        id={inputId}
                        type="password"
                        autoComplete="new-password"
                        spellCheck={false}
                        maxLength={2048}
                        placeholder="검증 후 저장할 검색 API 키 입력"
                        value={apiKey}
                        disabled={disabled}
                        onChange={(event) => setApiKey(event.target.value)}
                    />
                </div>

                <div className="provider-card-actions">
                    <Button
                        type="submit"
                        variant="primary"
                        size="sm"
                        disabled={disabled || !apiKey.trim()}
                        isLoading={pending === 'PUT'}
                    >
                        {pending === 'PUT' ? '키 검증 중…' : '키 검증 후 저장'}
                    </Button>
                    <Button
                        variant="danger"
                        size="sm"
                        disabled={disabled || !provider.key_configured}
                        isLoading={pending === 'DELETE'}
                        onClick={() => setConfirmDeleteOpen(true)}
                    >
                        {pending === 'DELETE' ? '삭제 중…' : '키 삭제'}
                    </Button>
                </div>
            </form>

            {feedback && (
                <AlertBanner tone={feedback.error ? 'danger' : 'success'} compact>
                    {feedback.text}
                </AlertBanner>
            )}

            {testResult && testResult.sample_titles.length > 0 && (
                <p className="web-search-test-result">
                    샘플 결과: {testResult.sample_titles.join(' · ')}
                </p>
            )}

            <div className="provider-catalog-bar">
                <span className="provider-catalog-meta">
                    {provider.key_configured
                        ? '실제 쿼리로 검색 응답을 바로 점검할 수 있습니다.'
                        : '키를 등록하면 테스트 검색과 에이전트 웹 검색이 활성화됩니다.'}
                </span>
                <Button
                    variant="secondary"
                    size="sm"
                    disabled={!provider.key_configured || disabled || pending !== null}
                    isLoading={pending === 'TEST'}
                    onClick={() => void runTestSearch()}
                >
                    {pending === 'TEST' ? '검색 중…' : '테스트 검색'}
                </Button>
            </div>

            <ConfirmDialog
                open={confirmDeleteOpen}
                title={`${provider.label} API 키 삭제`}
                description={`${provider.label}에 저장된 웹 검색 API 키를 삭제할까요? 다른 검색 공급자 키가 없으면 에이전트 웹 검색이 비활성화됩니다.`}
                confirmLabel="API 키 삭제"
                cancelLabel="취소"
                confirmVariant="danger"
                isPending={pending === 'DELETE'}
                onConfirm={() => void changeKey('DELETE')}
                onCancel={() => setConfirmDeleteOpen(false)}
            />
        </article>
    )
}
