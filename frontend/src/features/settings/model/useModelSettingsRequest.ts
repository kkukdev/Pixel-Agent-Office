/** 모델 설정 화면의 중복 쓰기·테스트 요청 제어 */

import { useCallback, useEffect, useRef, useState } from 'react'


/** 화면에서 동시에 한 건만 실행하며, 테스트처럼 폼에 종속된 요청은 범위 취소 가능 */
export type RunModelSettingsRequest = (
    request: (signal: AbortSignal) => Promise<void>,
    lifetime?: AbortSignal,
) => Promise<void>


/** 탭 전환 후에도 저장 상태를 유지하고 종료된 요청이 다음 요청의 잠금을 해제하지 않도록 제어 */
export function useModelSettingsRequest() {
    const active = useRef<AbortController | null>(null)
    const [pending, setPending] = useState(false)

    const run = useCallback<RunModelSettingsRequest>(async (request, lifetime) => {
        // 렌더링 전에 연달아 들어온 제출도 동기적으로 한 건만 수락
        if (active.current || lifetime?.aborted) return
        const controller = new AbortController()
        active.current = controller
        setPending(true)

        /** 이 요청이 아직 활성 상태일 때만 잠금 해제 */
        function release() {
            if (active.current !== controller) return
            active.current = null
            setPending(false)
        }

        /** 폼을 떠난 테스트 요청 취소 및 다음 요청 허용 */
        function cancel() {
            controller.abort()
            release()
        }

        lifetime?.addEventListener('abort', cancel, { once: true })
        try {
            await request(controller.signal)
        } finally {
            lifetime?.removeEventListener('abort', cancel)
            release()
        }
    }, [])

    useEffect(() => () => {
        const controller = active.current
        active.current = null
        controller?.abort()
    }, [])

    return { pending, run }
}
