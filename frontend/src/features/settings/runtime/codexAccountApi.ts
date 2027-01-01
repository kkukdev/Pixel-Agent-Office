/** 설치 관리 세션의 공식 Codex 계정 연결 요청과 응답 검증 */

import { requestJson } from '../../../shared/api/apiClient'

export const codexAccountLabels = {
    login_required: 'ChatGPT 로그인 대기',
    pending: '공식 브라우저 동의 대기',
    authenticated: 'ChatGPT 개인 유료 플랜 확인',
    plan_unconfirmed: 'ChatGPT 연결됨 · 지원 플랜 미확인',
    denied: '로그인 거절 또는 실패',
    cancelled: '로그인 취소됨',
    expired: '로그인 요청 만료',
    unsupported_version: '지원되는 Codex 버전 확인 필요',
    busy: '실행기에서 계정 처리 중',
    failed: '공식 로그인 응답 확인 실패',
    unavailable: '공식 로그인 기능 사용 불가',
}

export type CodexAccountAction = 'status' | 'start' | 'cancel' | 'logout'
export interface CodexAccountState {
    state: keyof typeof codexAccountLabels
    login_id?: string
    auth_url?: string
}

/** 새 탭에서 열기 전에 공식 동의 주소의 HTTPS 출처 확인 */
function isOfficialUrl(value: unknown): value is string {
    if (typeof value !== 'string' || value.length > 4096) return false
    try {
        const url = new URL(value)
        return url.origin === 'https://auth.openai.com' && url.pathname === '/oauth/authorize'
            && !url.username && !url.password && !url.hash
    } catch {
        return false
    }
}

/** 지정한 Codex 실행기에 고정된 계정 조작 한 건 전달 */
export async function requestCodexAccount(
    runnerId: string, action: CodexAccountAction, signal: AbortSignal, loginId?: string,
): Promise<CodexAccountState> {
    const result = await requestJson<Partial<CodexAccountState> | null>('/api/runtime/runners/codex/account', {
        method: 'POST', action: 'runtime-codex-account', cache: 'no-store',
        jsonBody: { runner_id: runnerId, action, login_id: loginId }, signal,
        fallbackMessage: '등록된 Codex 실행기의 계정 상태를 확인할 수 없습니다.',
    })
    if (!result || typeof result.state !== 'string' || !Object.hasOwn(codexAccountLabels, result.state)
        || (result.state === 'pending') !== (typeof result.login_id === 'string'
            && /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(result.login_id))
        || ((action === 'start' && result.state === 'pending')
            ? !isOfficialUrl(result.auth_url) : result.auth_url !== undefined)) {
        throw new Error('Codex 계정 응답 형식을 확인해 주세요.')
    }
    return { state: result.state, login_id: result.login_id, auth_url: result.auth_url }
}
