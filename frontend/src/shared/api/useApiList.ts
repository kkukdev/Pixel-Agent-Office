import { useEffect, useState } from 'react'


type ListState<T> =
  | { status: 'loading' }
  | { status: 'ready'; items: T[] }
  | { status: 'error'; message: string }


/** 컴포넌트가 사라지면 사용 중인 목록 요청을 취소 */
export function useApiList<T>(url: string, refreshCount = 0): ListState<T> {
    const [state, setState] = useState<ListState<T>>({ status: 'loading' })

    useEffect(() => {
        const controller = new AbortController()

        async function load() {
            try {
                const response = await fetch(url, { signal: controller.signal, cache: 'no-store' })

                if (response.status === 401) {
                    throw new Error('관리자 로그인이 필요합니다.')
                }
                if (response.status === 403) {
                    throw new Error('관리자 권한이 필요합니다.')
                }
                if (!response.ok) {
                    throw new Error('목록을 불러오지 못했습니다.')
                }

                const items: unknown = await response.json()
                if (!Array.isArray(items)) {
                    throw new Error('목록 응답 형식이 올바르지 않습니다.')
                }

                if (!controller.signal.aborted) {
                    setState({
                        status: 'ready',
                        items: items as T[],
                    })
                }
            } catch (error) {
                if (!controller.signal.aborted) {
                    setState({
                        status: 'error',
                        message: error instanceof Error ? error.message : '목록을 불러오지 못했습니다.',
                    })
                }
            }
        }

        void load()

        return () => controller.abort()
    }, [url, refreshCount])

    return state
}
