import { useEffect, useState } from 'react'

import { getErrorMessage, requestJson } from './apiClient'


export type ActiveListState<T> =
    | { status: 'loading' }
    | { status: 'ready'; items: T[] }
    | { status: 'error'; message: string }

export type ListState<T> =
    | { status: 'idle' }
    | ActiveListState<T>

type TrackedListState<T> = {
    url: string
    state: ActiveListState<T>
}


/**
 * 지정된 API 엔드포인트에서 배열 목록을 조회하고 상태(idle·loading·ready·error)를 추적하는 훅
 * 컴포넌트가 언마운트되거나 url이 null이면 요청을 보류·취소
 *
 * @param url 목록 조회 API 경로(null이면 조회 생략 후 idle 반환)
 * @param refreshCount 재조회를 유발하는 리비전 카운터
 * @returns 현재 목록 조회 상태 객체
 */
export function useApiList<T>(url: string, refreshCount?: number): ActiveListState<T>
export function useApiList<T>(url: string | null, refreshCount?: number): ListState<T>
export function useApiList<T>(url: string | null, refreshCount = 0): ListState<T> {
    const [tracked, setTracked] = useState<TrackedListState<T> | null>(null)

    useEffect(() => {
        if (url === null) {
            return
        }

        const targetUrl = url
        const controller = new AbortController()

        async function load() {
            try {
                const items = await requestJson<unknown>(targetUrl, {
                    signal: controller.signal,
                    fallbackMessage: '목록을 불러오지 못했습니다.',
                    statusMessages: {
                        401: '관리자 로그인이 필요합니다.',
                        403: '관리자 권한이 필요합니다.',
                    },
                })
                if (!Array.isArray(items)) {
                    throw new Error('목록 응답 형식이 올바르지 않습니다.')
                }

                if (!controller.signal.aborted) {
                    setTracked({
                        url: targetUrl,
                        state: {
                            status: 'ready',
                            items: items as T[],
                        },
                    })
                }
            } catch (error) {
                if (!controller.signal.aborted) {
                    setTracked({
                        url: targetUrl,
                        state: {
                            status: 'error',
                            message: getErrorMessage(error, '목록을 불러오지 못했습니다.'),
                        },
                    })
                }
            }
        }

        void load()

        return () => controller.abort()
    }, [url, refreshCount])

    if (url === null) {
        return { status: 'idle' }
    }
    if (tracked === null || tracked.url !== url) {
        return { status: 'loading' }
    }
    return tracked.state
}
