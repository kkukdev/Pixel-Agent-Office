/**
 * 토큰·요청 본문·자격 증명을 배제하고 식별자·상태 코드·경과 시간·오류 코드만 기록하는 경량 클라이언트 로그 유틸리티
 */

export type ClientLogLevel = 'info' | 'warn' | 'error'

export interface ClientLogFields {
    area?: string
    action?: string
    method?: string
    path?: string
    status?: number | string
    elapsedMs?: number
    errorCode?: string
    taskId?: string
    roleId?: string
    provider?: string
    modelId?: string
    projectId?: string
    pullNumber?: number
    seatCount?: number
}


/**
 * 요청 URL에서 쿼리스트링과 해시를 제거해 경로 부분만 안전하게 추출
 *
 * @param url 원본 요청 URL 또는 경로 문자열
 * @returns 쿼리·해시가 제거된 경로 문자열
 */
export function sanitizeLogPath(url: string): string {
    const queryIndex = url.search(/[?#]/)
    const withoutQuery = queryIndex === -1 ? url : url.slice(0, queryIndex)
    try {
        if (/^https?:\/\//i.test(withoutQuery)) {
            return new URL(withoutQuery).pathname
        }
    } catch {
        return withoutQuery
    }
    return withoutQuery
}


/**
 * 예외 객체에서 원문 메시지 대신 분류 가능한 오류 코드 또는 예외 이름 추출
 *
 * @param error catch 블록에서 수신한 예외 값
 * @returns 안전한 오류 코드 문자열
 */
export function classifyClientError(error: unknown): string {
    if (error && typeof error === 'object' && 'status' in error && typeof error.status === 'number') {
        return `http_${error.status}`
    }
    if (error instanceof DOMException && error.name) {
        return error.name
    }
    if (error instanceof Error && error.name) {
        return error.name
    }
    return 'unknown_error'
}


/**
 * 허용된 비민감 식별자 필드만 포함한 구조화 클라이언트 운영 이벤트 출력
 *
 * @param event 기록할 이벤트 이름
 * @param fields 허용된 비민감 컨텍스트 필드 묶음
 * @param level 콘솔 출력 심각도(`info` | `warn` | `error`)
 */
export function logClientEvent(
    event: string,
    fields: ClientLogFields = {},
    level: ClientLogLevel = 'info',
): void {
    const payload: Record<string, string | number> = {
        timestamp: new Date().toISOString(),
        level,
        event,
    }

    for (const [key, value] of Object.entries(fields)) {
        if (value !== undefined) {
            payload[key] = value
        }
    }

    if (level === 'error') {
        console.error('[office]', payload)
    } else if (level === 'warn') {
        console.warn('[office]', payload)
    } else {
        console.info('[office]', payload)
    }
}
