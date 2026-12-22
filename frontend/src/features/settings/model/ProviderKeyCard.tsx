import { useId, useState } from 'react'

import { getErrorMessage, requestVoid } from '../../../shared/api/apiClient'
import { classifyClientError, logClientEvent } from '../../../shared/log/clientLog'
import { AlertBanner, Badge, Button, ConfirmDialog } from '../../../shared/ui'
import { MODEL_SETTINGS_PATH, type ProviderSettings } from './modelSettingsValidation'
import './ProviderKeyCard.css'


export interface ProviderKeyCardProps {
    provider: ProviderSettings
    catalogCount: number
    isLoadingCatalog: boolean
    disabled: boolean
    onSaving: (saving: boolean) => void
    onSaved: (configured: boolean) => void
    onLoadCatalog: () => void
}


/**
 * 개별 LLM 공급자의 API 키 검증·저장·삭제 및 모델 카탈로그 조회 카드
 *
 * @param props 공급자 상태, 카탈로그 건수 및 저장/조회 콜백
 * @returns 공급자 카드 JSX 요소
 */
export function ProviderKeyCard({
    provider,
    catalogCount,
    isLoadingCatalog,
    disabled,
    onSaving,
    onSaved,
    onLoadCatalog,
}: ProviderKeyCardProps) {
    const inputId = useId()
    const [apiKey, setApiKey] = useState('')
    const [pending, setPending] = useState<'PUT' | 'DELETE' | null>(null)
    const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false)
    const [feedback, setFeedback] = useState<{ error: boolean; text: string } | null>(null)

    async function changeKey(method: 'PUT' | 'DELETE') {
        const key = apiKey.trim()
        if (disabled || pending || (method === 'PUT' && !key)) return

        setPending(method)
        onSaving(true)
        setFeedback(null)
        setApiKey('')
        try {
            await requestVoid(`${MODEL_SETTINGS_PATH}/providers/${encodeURIComponent(provider.provider_id)}/key`, {
                method,
                action: method === 'PUT' ? 'provider-key-update' : 'provider-key-delete',
                ...(method === 'PUT' ? { jsonBody: { api_key: key } } : {}),
                fallbackMessage: 'API 키를 변경하지 못했습니다.',
            })
            setConfirmDeleteOpen(false)
            logClientEvent(
                method === 'PUT' ? 'provider_key_saved' : 'provider_key_deleted',
                {
                    area: 'settings',
                    provider: provider.provider_id,
                    status: method === 'PUT' ? 'saved' : 'deleted',
                },
            )
            onSaved(method === 'PUT')
            setFeedback({
                error: false,
                text: method === 'PUT'
                    ? '키를 검증하고 저장했습니다. 새 요청부터 적용됩니다.'
                    : 'API 키를 삭제했습니다.',
            })
        } catch (error) {
            setConfirmDeleteOpen(false)
            logClientEvent(
                'provider_key_change_failed',
                {
                    area: 'settings',
                    action: method === 'PUT' ? 'provider-key-update' : 'provider-key-delete',
                    provider: provider.provider_id,
                    errorCode: classifyClientError(error),
                },
                'warn',
            )
            setFeedback({ error: true, text: getErrorMessage(error, 'API 키 변경 실패') })
        } finally {
            setPending(null)
            onSaving(false)
        }
    }

    return (
        <article
            className={`provider-card${provider.key_configured ? ' provider-card--configured' : ''}`}
            aria-label={`${provider.label} 공급자 설정`}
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
                        {provider.key_configured ? `${provider.label} API 키 교체` : `${provider.label} API 키 등록`}
                    </label>
                    <input
                        id={inputId}
                        type="password"
                        autoComplete="new-password"
                        spellCheck={false}
                        maxLength={2048}
                        placeholder="검증 후 암호화 저장할 API 키 입력"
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

            <div className="provider-catalog-bar">
                <span className="provider-catalog-meta">
                    {isLoadingCatalog
                        ? '모델 후보 목록을 불러오는 중입니다…'
                        : catalogCount > 0
                            ? `모델 후보 ${catalogCount}개 로드됨`
                            : provider.key_configured
                                ? '모델 후보 목록을 조회할 수 있습니다.'
                                : '키를 등록하면 모델 목록을 조회할 수 있습니다.'}
                </span>
                <Button
                    variant="secondary"
                    size="sm"
                    disabled={!provider.key_configured || disabled || isLoadingCatalog}
                    isLoading={isLoadingCatalog}
                    onClick={onLoadCatalog}
                >
                    {isLoadingCatalog ? '목록 조회 중…' : (catalogCount > 0 ? '목록 새로고침' : '모델 목록 조회')}
                </Button>
            </div>

            <ConfirmDialog
                open={confirmDeleteOpen}
                title={`${provider.label} API 키 삭제`}
                description={`${provider.label}에 저장된 API 키를 삭제할까요? 삭제 후에는 새 키를 다시 등록하기 전까지 이 공급자의 모델을 호출할 수 없습니다.`}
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
