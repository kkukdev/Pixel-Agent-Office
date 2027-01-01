import { useEffect, useRef, useState } from 'react'

import { getErrorMessage } from '../../../shared/api/apiClient'
import { AlertBanner, Badge, Button } from '../../../shared/ui'
import { readAntigravityAccountStatus, runnerStates, type RunnerSettings } from './runnerSettingsApi'

interface AntigravityAccountControlsProps {
    runnerId: string
    initialStatus: RunnerSettings['status']
    saving: boolean
    onAccountGuideOpened: () => void
    onAccountChecked: () => void
}

const officialLoginDocs = 'https://antigravity.google/docs/install/?tab=cli'
const composeCommand = 'docker compose -f compose.antigravity.yaml run --rm --entrypoint /opt/agy/agy antigravity-read'

/** 실행기 터미널의 공식 Google 로그인 안내와 사용자가 요청한 연결 확인 */
export function AntigravityAccountControls({
    runnerId, initialStatus, saving, onAccountGuideOpened, onAccountChecked,
}: AntigravityAccountControlsProps) {
    const [status, setStatus] = useState(initialStatus)
    const [guide, setGuide] = useState<'login' | 'switch' | null>(null)
    const [checking, setChecking] = useState(false)
    const [feedback, setFeedback] = useState<{ message: string; tone: 'info' | 'warning' | 'success' } | null>(null)
    const currentRequest = useRef<AbortController | null>(null)

    useEffect(() => () => currentRequest.current?.abort(), [])

    /** 계정 변경 전 열려 있던 모델 목록을 닫고 공식 터미널 안내 표시 */
    function openGuide() {
        setGuide(status === 'authenticated' ? 'switch' : 'login')
        setFeedback(null)
        onAccountGuideOpened()
    }

    /** 다른 실행기로 전환되거나 안내를 닫은 뒤 늦게 도착하는 응답 무시 */
    async function checkAccount() {
        if (currentRequest.current || saving) return
        const controller = new AbortController()
        currentRequest.current = controller
        setChecking(true)
        setFeedback(null)
        try {
            const latest = await readAntigravityAccountStatus(runnerId, controller.signal)
            if (controller.signal.aborted) return
            setStatus(latest)
            if (latest === 'authenticated') {
                setGuide(null)
                setFeedback({ tone: 'success', message: 'Antigravity CLI에 로그인되어 있습니다. 개인 유료 플랜과 실행 준비는 별도로 확인해 주세요.' })
            } else if (latest === 'login_required') {
                setFeedback({ tone: 'info', message: '아직 로그인되지 않았습니다. 터미널에서 로그인을 마친 뒤 다시 확인해 주세요.' })
            } else {
                setFeedback({ tone: 'warning', message: '계정 상태 확인에 실패했습니다. 전용 실행기를 확인한 뒤 다시 시도해 주세요.' })
            }
            onAccountChecked()
        } catch (failure) {
            if (!controller.signal.aborted) {
                setStatus('unknown')
                setFeedback({ tone: 'warning', message: getErrorMessage(failure, 'Google 로그인 상태를 확인하지 못했습니다.') })
                onAccountChecked()
            }
        } finally {
            // 취소한 요청이 다시 시작한 확인의 진행 상태를 덮어쓰지 않도록 현재 요청만 정리
            if (currentRequest.current === controller) {
                currentRequest.current = null
                setChecking(false)
            }
        }
    }

    /** 앱의 안내를 닫고 공식 CLI의 진행 여부는 사용자에게 맡김 */
    function cancelGuide() {
        currentRequest.current?.abort()
        currentRequest.current = null
        setChecking(false)
        setGuide(null)
        setFeedback({ tone: 'info', message: '로그인 안내를 취소했습니다. CLI가 실행 중이면 터미널에서도 종료해 주세요.' })
    }

    return (
        <div className="runtime-account-controls">
            <div className="runtime-profile-actions">
                <Badge tone={status === 'connection_error' ? 'warning' : 'neutral'}>{runnerStates[status]}</Badge>
                {!guide && <Button size="sm" disabled={saving || checking} onClick={openGuide}>
                    {status === 'authenticated' ? 'Google 계정 변경 안내' : 'Google 로그인 안내'}
                </Button>}
                <Button size="sm" variant="secondary" isLoading={checking} disabled={saving || checking}
                    onClick={() => { void checkAccount() }}>
                    {guide ? '로그인 결과 확인' : 'Google 연결 확인'}
                </Button>
                {guide && <Button size="sm" variant="ghost" onClick={cancelGuide}>안내 취소</Button>}
            </div>
            {guide && (
                <div className="runtime-profile-form">
                    <p>실행기를 중지한 뒤 전용 홈이 설정된 <code>agent-server/</code> 터미널에서 진행하세요.</p>
                    {guide === 'switch' && <p>기존 계정에서 로그아웃하려면 <code>{composeCommand} logout</code>을 실행하세요.</p>}
                    <p><code>{composeCommand} login --no-browser</code></p>
                    <p>CLI가 출력한 Google 로그인 페이지에서 본인의 개인 계정으로 동의하고, 승인 코드는 같은 CLI 프롬프트에 입력하세요.</p>
                    <p>실행기를 시작한 뒤 <strong>로그인 결과 확인</strong>을 누르세요. 실행을 허용하기 전에 공식 화면에서 Google AI Pro·Ultra 유료 개인 플랜과 크레딧 차단 설정을 확인하세요.</p>
                    <a href={officialLoginDocs} target="_blank" rel="noreferrer">Google 공식 CLI 로그인 문서</a>
                </div>
            )}
            {feedback && <AlertBanner tone={feedback.tone} compact>{feedback.message}</AlertBanner>}
        </div>
    )
}
