import { useEffect, useState } from 'react'

import { apiFetch, createApiError, requestVoid } from '../../shared/api/apiClient'
import { Badge, Button } from '../../shared/ui'
import './GitHubAccount.css'


export type AccountAuthStatus = 'loading' | 'signed-out' | 'signed-in' | 'error'

type AccountState =
    | { status: 'loading' }
    | { status: 'signed-out' }
    | { status: 'signed-in'; login: string }
    | { status: 'error' }

const authPath = '/api/auth/github'


function GitHubGlyph() {
    return (
        <svg
            className="github-account-icon"
            viewBox="0 0 16 16"
            fill="currentColor"
            aria-hidden="true"
        >
            <path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27s1.36.09 2 .27c1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.01 8.01 0 0 0 16 8c0-4.42-3.58-8-8-8Z" />
        </svg>
    )
}


/**
 * 관리자 GitHub 세션 상태를 조회하고 로그인 링크·계정명·로그아웃 버튼을 제공하는 헤더 컴포넌트
 *
 * @param props 연결 상태 변경 콜백 및 세부 인증 상태 전달 콜백
 * @returns GitHub 계정 상태 UI 요소
 */
export function GitHubAccount({
    onConnectionChange,
    onAuthStatusChange,
}: {
    onConnectionChange: (connected: boolean) => void
    onAuthStatusChange?: (status: AccountAuthStatus) => void
}) {
    const [account, setAccount] = useState<AccountState>({ status: 'loading' })
    const [isSigningOut, setIsSigningOut] = useState(false)
    const [logoutError, setLogoutError] = useState(false)

    useEffect(() => {
        const controller = new AbortController()

        async function loadAccount() {
            try {
                const response = await apiFetch(`${authPath}/session`, {
                    signal: controller.signal,
                })

                // 401 응답은 오류가 아닌 미로그인 상태로 처리
                if (response.status === 401) {
                    if (!controller.signal.aborted) {
                        setAccount({ status: 'signed-out' })
                        onAuthStatusChange?.('signed-out')
                    }
                    return
                }
                if (!response.ok) {
                    throw await createApiError(response, 'GitHub 세션 조회 실패')
                }

                const data = await response.json()
                if (typeof data?.login !== 'string' || !data.login) {
                    throw new Error('GitHub 사용자명 누락')
                }
                if (!controller.signal.aborted) {
                    setAccount({ status: 'signed-in', login: data.login })
                    onAuthStatusChange?.('signed-in')
                    onConnectionChange(true)
                }
            } catch {
                if (!controller.signal.aborted) {
                    setAccount({ status: 'error' })
                    onAuthStatusChange?.('error')
                }
            }
        }

        void loadAccount()
        return () => controller.abort()
    }, [onConnectionChange, onAuthStatusChange])

    async function signOut() {
        setIsSigningOut(true)
        setLogoutError(false)

        try {
            await requestVoid(`${authPath}/logout`, {
                method: 'POST',
                action: 'github-logout',
                expectedStatus: 204,
                fallbackMessage: 'GitHub 로그아웃 실패',
            })

            setAccount({ status: 'signed-out' })
            onAuthStatusChange?.('signed-out')
            onConnectionChange(false)
        } catch {
            setLogoutError(true)
        } finally {
            setIsSigningOut(false)
        }
    }

    if (account.status === 'loading') {
        return (
            <div className="github-account">
                <Badge tone="neutral" role="status">GitHub 확인 중…</Badge>
            </div>
        )
    }

    if (account.status === 'error') {
        return (
            <div className="github-account">
                <Badge tone="danger" role="alert">GitHub 연결 확인 실패</Badge>
            </div>
        )
    }

    if (account.status === 'signed-out') {
        return (
            <div className="github-account">
                <a className="github-account-login" href={`${authPath}/login`}>
                    <GitHubGlyph />
                    <span>GitHub 계정 연결</span>
                </a>
            </div>
        )
    }

    return (
        <div className="github-account">
            <span className="github-account-user" title={`GitHub @${account.login}`}>
                <GitHubGlyph />
                <span>@{account.login}</span>
            </span>
            <Button
                variant="ghost"
                size="sm"
                onClick={() => void signOut()}
                isLoading={isSigningOut}
            >
                {isSigningOut ? '로그아웃 중…' : '로그아웃'}
            </Button>
            {logoutError && (
                <span className="github-account-error" role="alert">
                    로그아웃하지 못했습니다.
                </span>
            )}
        </div>
    )
}
