/** 공식 Google 로그인 관리 요청과 공개 상태 계약 */

import { requestJson } from '../../../shared/api/apiClient'

export const antigravityLoginLabels = {
    pending: 'Google 로그인 대기 중',
    authenticated: 'Google 계정 연결됨',
    cancelled: 'Google 로그인 취소됨',
    expired: 'Google 로그인 요청 만료',
    busy: '실행기에서 다른 요청을 처리 중입니다. 잠시 후 다시 시도해 주세요.',
    failed: '공식 Google 로그인에 실패했습니다. 실행기를 확인한 뒤 다시 시도해 주세요.',
}

export type AntigravityLoginAction = 'start' | 'status' | 'submit' | 'cancel'
export interface AntigravityLoginState {
    state: keyof typeof antigravityLoginLabels
    login_id?: string
    auth_url?: string
}

/** 현재 계정 연결 응답에 Google 공식 HTTPS 페이지 링크만 허용 */
function isGoogleLoginUrl(value: unknown): value is string {
    if (typeof value !== 'string' || value.length > 4096 || /[^!-~]|[\\#]/.test(value)) return false
    try {
        const url = new URL(value)
        return value.startsWith('https://accounts.google.com/') && url.origin === 'https://accounts.google.com'
            && (url.pathname === '/o/oauth2/v2/auth' || url.pathname === '/o/oauth2/auth')
            && Boolean(url.search) && !url.username && !url.password && !url.hash
    } catch {
        return false
    }
}

/** 같은 실행기와 로그인 ID에 한정된 요청 전송 및 응답 검증 */
export async function requestAntigravityLogin(
    runnerId: string, action: AntigravityLoginAction, signal: AbortSignal, loginId?: string, code?: string,
): Promise<AntigravityLoginState> {
    const result = await requestJson<Partial<AntigravityLoginState> | null>('/api/runtime/runners/antigravity/account', {
        method: 'POST', action: 'runtime-antigravity-account', cache: 'no-store',
        jsonBody: { runner_id: runnerId, action, login_id: loginId, code }, signal,
        fallbackMessage: '등록된 Antigravity 실행기의 공식 Google 로그인을 확인하지 못했습니다.',
    })
    if (!result || typeof result.state !== 'string' || !Object.hasOwn(antigravityLoginLabels, result.state)
        || (result.state === 'pending' ? (
            typeof result.login_id !== 'string' || !/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(result.login_id)
            || (loginId !== undefined && result.login_id !== loginId)
        ) : result.login_id !== undefined)
        || (result.auth_url !== undefined && (result.state !== 'pending'
            || (action !== 'start' && action !== 'status') || !isGoogleLoginUrl(result.auth_url)))) {
        throw new Error('Antigravity 계정 응답 형식을 확인해 주세요.')
    }
    return { state: result.state, login_id: result.login_id, auth_url: result.auth_url }
}
