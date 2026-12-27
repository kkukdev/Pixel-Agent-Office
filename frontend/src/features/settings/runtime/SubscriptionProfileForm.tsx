import { useEffect, useId, useState } from 'react'

import { getErrorMessage } from '../../../shared/api/apiClient'
import { AlertBanner, Button } from '../../../shared/ui'
import type { RunModelSettingsRequest } from '../model/useModelSettingsRequest'
import {
    readSubscriptionModels, saveSubscriptionProfile, subscriptionEffortLabel, subscriptionLabels, subscriptionModelLabel,
    type RuntimeProfileStatus, type SubscriptionModel, type SubscriptionOptions, type SubscriptionProvider,
} from './runtimeApi'

type ModelResult = { models: SubscriptionModel[] } | { error: string }
type Feedback = { message: string; error: boolean }

interface SubscriptionProfileFormProps {
    provider: SubscriptionProvider
    profile: RuntimeProfileStatus
    saving: boolean
    runRequest: RunModelSettingsRequest
    onSaved: (profile: RuntimeProfileStatus) => void
}

/** 현재 계정 목록에 따라 구독 CLI 프로필의 모델과 추론 강도 수정 */
export function SubscriptionProfileForm({ provider, profile, saving, runRequest, onSaved }: SubscriptionProfileFormProps) {
    const id = useId()
    const stored = profile[provider] ?? null
    const [draft, setDraft] = useState<SubscriptionOptions | null>(stored)
    const [result, setResult] = useState<ModelResult | null>(null)
    const [revision, setRevision] = useState(0)
    const [feedback, setFeedback] = useState<Feedback | null>(null)

    useEffect(() => {
        const controller = new AbortController()
        void readSubscriptionModels(provider, controller.signal).then((models) => {
            if (!controller.signal.aborted) setResult({ models })
        }).catch((error: unknown) => {
            if (!controller.signal.aborted) {
                setResult({ error: getErrorMessage(error, subscriptionLabels[provider] + ' 모델을 조회하지 못했습니다.') })
            }
        })
        return () => controller.abort()
    }, [provider, revision])

    const models = result && 'models' in result ? result.models : undefined
    const model = models?.find((entry) => entry.model_id === draft?.model_id)
    const available = !!model && !!draft && (draft.effort === null || model.efforts.includes(draft.effort))
    const changed = draft?.model_id !== stored?.model_id || draft?.effort !== stored?.effort

    /** 허용된 조합만 제출하고 성공 시 서버에서 다시 확인한 상태로 교체 */
    async function save() {
        if (!draft || !available || !changed || saving) return
        setFeedback(null)
        await runRequest(async (signal) => {
            try {
                const updated = await saveSubscriptionProfile(provider, profile.profile_id, draft, stored, signal)
                if (signal.aborted) return
                onSaved(updated)
                setFeedback({ message: '프로필 모델 설정을 저장했습니다.', error: false })
            } catch (error) {
                if (!signal.aborted) {
                    setFeedback({ message: getErrorMessage(error, '프로필 모델 설정을 저장하지 못했습니다.'), error: true })
                }
            }
        })
    }

    /** 이전 모델 목록을 비워 재조회 결과가 올 때까지 저장 차단 */
    function refreshModels() {
        setResult(null)
        setRevision((value) => value + 1)
    }

    return (
        <form className="runtime-profile-form" onSubmit={(event) => { event.preventDefault(); void save() }}>
            {!result && <p role="status">사용 가능한 모델을 확인하는 중입니다.</p>}
            {result && 'error' in result && (
                <AlertBanner tone="warning" compact>{result.error}</AlertBanner>
            )}
            {models && (
                <>
                    {!models.length && <p role="status">현재 실행기에 사용할 수 있는 모델이 없습니다.</p>}
                    <div className="runtime-profile-fields">
                        <div className="settings-field">
                            <label htmlFor={id + '-model'}>모델</label>
                            <select
                                id={id + '-model'}
                                value={draft?.model_id ?? ''}
                                disabled={saving || !models.length}
                                onChange={(event) => {
                                    setDraft({ model_id: event.target.value, effort: null })
                                    setFeedback(null)
                                }}
                            >
                                <option value="" disabled>모델 선택</option>
                                {draft && !model && (
                                    <option value={draft.model_id} disabled>{subscriptionModelLabel(provider, draft.model_id)} · 사용 불가</option>
                                )}
                                {models.map((entry) => (
                                    <option key={entry.model_id} value={entry.model_id}>{subscriptionModelLabel(provider, entry.model_id)}</option>
                                ))}
                            </select>
                        </div>
                        <div className="settings-field">
                            <label htmlFor={id + '-effort'}>추론 강도</label>
                            <select
                                id={id + '-effort'}
                                value={draft?.effort ?? ''}
                                disabled={saving || !model}
                                onChange={(event) => {
                                    if (!draft || !model) return
                                    const effort = model.efforts.find((entry) => entry === event.target.value) ?? null
                                    setDraft({ ...draft, effort })
                                    setFeedback(null)
                                }}
                            >
                                <option value="">모델 기본값</option>
                                {draft?.effort && !model?.efforts.includes(draft.effort) && (
                                    <option value={draft.effort} disabled>{subscriptionEffortLabel(provider, draft.effort)} · 사용 불가</option>
                                )}
                                {model?.efforts.map((effort) => (
                                    <option key={effort} value={effort}>{subscriptionEffortLabel(provider, effort)}</option>
                                ))}
                            </select>
                        </div>
                    </div>
                </>
            )}
            <div className="runtime-profile-actions">
                <Button type="submit" size="sm" variant="primary" isLoading={saving} disabled={!available || !changed || saving}>
                    저장
                </Button>
                <Button type="button" size="sm" variant="ghost" onClick={refreshModels} disabled={!result || saving}>
                    모델 목록 새로고침
                </Button>
            </div>
            {feedback && <AlertBanner tone={feedback.error ? 'danger' : 'success'} compact>{feedback.message}</AlertBanner>}
        </form>
    )
}
