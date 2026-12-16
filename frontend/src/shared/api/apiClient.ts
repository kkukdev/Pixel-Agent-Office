/**
 * 백엔드 API 공통 HTTP 요청·오류 파싱 유틸리티
 */

import { classifyClientError, logClientEvent, sanitizeLogPath } from '../log/clientLog'

export type StatusMessageMap = Partial<Record<number, string>>

export interface ApiRequestOptions extends Omit<RequestInit, 'body' | 'headers'> {
    action?: string
    jsonBody?: unknown
    headers?: HeadersInit
}

export interface ApiResponseCheckOptions extends ApiRequestOptions {
    fallbackMessage: string
    expectedStatus?: number | readonly number[]
    statusMessages?: StatusMessageMap
}

export class ApiError extends Error {
    readonly status: number
    readonly detail: string | null

    /**
     * HTTP 상태 코드와 서버 detail 메시지를 보존하는 API 오류 객체 생성
     *
     * @param message 사용자에게 표시할 최종 오류 메시지
     * @param status HTTP 응답 상태 코드
     * @param detail 서버 JSON 응답의 detail 문자열
     */
    constructor(message: string, status: number, detail: string | null = null) {
        super(message)
        this.name = 'ApiError'
        this.status = status
        this.detail = detail
    }
}

/**
 * `X-Office-Action`과 JSON `Content-Type`을 포함한 요청 헤더 구성
 *
 * @param options 액션 헤더·JSON 본문 여부·추가 헤더 설정
 * @returns 병합된 요청 헤더 객체
 */
export function buildOfficeHeaders({
    action,
    hasJsonBody = false,
    headers,
}: {
    action?: string
    hasJsonBody?: boolean
    headers?: HeadersInit
}): Headers {
    const merged = new Headers(headers)
    if (hasJsonBody && !merged.has('Content-Type')) {
        merged.set('Content-Type', 'application/json')
    }
    if (action) {
        merged.set('X-Office-Action', action)
    }
    return merged
}

/**
 * 오류 응답 JSON에서 FastAPI `detail` 문자열 추출
 *
 * @param response 실패한 Fetch Response 객체
 * @returns 문자열 형태의 `detail` 값 또는 null
 */
export async function readApiErrorDetail(response: Response): Promise<string | null> {
    const payload: unknown = await response.json().catch(() => null)
    if (
        typeof payload === 'object'
        && payload !== null
        && 'detail' in payload
        && typeof payload.detail === 'string'
        && payload.detail.length > 0
    ) {
        return payload.detail
    }
    return null
}

/**
 * HTTP 오류 응답을 상태별 안내 문구와 서버 detail 기준의 `ApiError`로 변환
 *
 * @param response 실패한 Fetch Response 객체
 * @param fallbackMessage 상태 매핑과 detail이 모두 없을 때 사용할 기본 메시지
 * @param statusMessages 상태 코드별 우선 안내 메시지 매핑
 * @returns 생성된 `ApiError` 인스턴스
 */
export async function createApiError(
    response: Response,
    fallbackMessage: string,
    statusMessages?: StatusMessageMap,
): Promise<ApiError> {
    const detail = await readApiErrorDetail(response)
    const mappedMessage = statusMessages?.[response.status]
    const message = mappedMessage ?? detail ?? fallbackMessage
    return new ApiError(message, response.status, detail)
}

function isExpectedStatus(
    response: Response,
    expectedStatus?: number | readonly number[],
): boolean {
    if (expectedStatus === undefined) {
        return response.ok
    }
    if (typeof expectedStatus === 'number') {
        return response.status === expectedStatus
    }
    return expectedStatus.includes(response.status)
}

/**
 * 공통 헤더 구성과 GET 기본 `no-store` 캐시 정책을 적용한 `fetch` 래퍼
 *
 * @param url 요청 대상 API 경로
 * @param options 액션 헤더·JSON 본문·표준 RequestInit 옵션
 * @returns Fetch Response 객체
 */
export async function apiFetch(
    url: string,
    options: ApiRequestOptions = {},
): Promise<Response> {
    const {
        action,
        jsonBody,
        headers,
        method = 'GET',
        cache,
        ...rest
    } = options
    const normalizedMethod = method.toUpperCase()
    const hasJsonBody = jsonBody !== undefined
    const resolvedHeaders = buildOfficeHeaders({ action, hasJsonBody, headers })
    const resolvedCache = cache ?? (normalizedMethod === 'GET' ? 'no-store' : undefined)
    const logPath = sanitizeLogPath(url)
    const startedAt = performance.now()

    try {
        const response = await fetch(url, {
            ...rest,
            method: normalizedMethod,
            headers: resolvedHeaders,
            ...(resolvedCache !== undefined ? { cache: resolvedCache } : {}),
            ...(hasJsonBody ? { body: JSON.stringify(jsonBody) } : {}),
        })
        const elapsedMs = Math.round(performance.now() - startedAt)

        if (!response.ok) {
            logClientEvent(
                'api_request_failed',
                {
                    area: 'api',
                    action,
                    method: normalizedMethod,
                    path: logPath,
                    status: response.status,
                    elapsedMs,
                },
                response.status >= 500 ? 'error' : 'warn',
            )
        } else if (normalizedMethod !== 'GET') {
            logClientEvent('api_request_completed', {
                area: 'api',
                action,
                method: normalizedMethod,
                path: logPath,
                status: response.status,
                elapsedMs,
            })
        }

        return response
    } catch (error) {
        if (!(error instanceof DOMException && error.name === 'AbortError')) {
            logClientEvent(
                'api_request_error',
                {
                    area: 'api',
                    action,
                    method: normalizedMethod,
                    path: logPath,
                    elapsedMs: Math.round(performance.now() - startedAt),
                    errorCode: classifyClientError(error),
                },
                'error',
            )
        }
        throw error
    }
}

/**
 * API 요청 실행 후 상태 검증과 JSON 본문 파싱 수행
 *
 * @param url 요청 대상 API 경로
 * @param options 요청·상태 검증·오류 메시지 옵션
 * @returns 파싱된 JSON 응답 데이터
 */
export async function requestJson<T = unknown>(
    url: string,
    options: ApiResponseCheckOptions,
): Promise<T> {
    const { fallbackMessage, expectedStatus, statusMessages, ...fetchOptions } = options
    const response = await apiFetch(url, fetchOptions)
    if (!isExpectedStatus(response, expectedStatus)) {
        throw await createApiError(response, fallbackMessage, statusMessages)
    }
    return response.json() as Promise<T>
}

/**
 * 응답 본문이 없는 API 요청 실행 및 상태 코드 검증 수행
 *
 * @param url 요청 대상 API 경로
 * @param options 요청·상태 검증·오류 메시지 옵션
 */
export async function requestVoid(
    url: string,
    options: ApiResponseCheckOptions,
): Promise<void> {
    const { fallbackMessage, expectedStatus, statusMessages, ...fetchOptions } = options
    const response = await apiFetch(url, fetchOptions)
    if (!isExpectedStatus(response, expectedStatus)) {
        throw await createApiError(response, fallbackMessage, statusMessages)
    }
}

/**
 * 알 수 없는 예외 객체에서 사용자 표시용 오류 메시지 추출
 *
 * @param error catch 블록에서 수신한 예외 값
 * @param fallbackMessage Error 인스턴스가 아닐 때 반환할 기본 메시지
 * @returns 사용자 안내 메시지 문자열
 */
export function getErrorMessage(error: unknown, fallbackMessage: string): string {
    return error instanceof Error ? error.message : fallbackMessage
}
