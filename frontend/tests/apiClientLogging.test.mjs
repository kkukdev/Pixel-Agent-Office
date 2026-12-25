/** 공통 API 요청의 오류 매핑과 콘솔 로그 민감정보 비노출 회귀 검증 */

import assert from 'node:assert/strict'
import { after, before, test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { createServer } from 'vite'

let server
let apiClient

before(async () => {
    // 실제 TypeScript 모듈을 해석하면서 HTTP 서버와 파일 감시 비활성화
    server = await createServer({
        root: fileURLToPath(new URL('..', import.meta.url)),
        configFile: false,
        optimizeDeps: { noDiscovery: true, include: [] },
        server: { middlewareMode: true, watch: null, ws: false },
    })
    apiClient = await server.ssrLoadModule('/src/shared/api/apiClient.ts')
})

after(async () => {
    await server?.close()
})

/** 콘솔 출력 대신 모든 심각도의 구조화 로그 수집 */
function captureLogs(context) {
    const records = []
    for (const level of ['info', 'warn', 'error']) {
        context.mock.method(console, level, (...args) => records.push({ level, args }))
    }
    return records
}

test('HTTP 오류 응답은 상태를 유지하고 요청·응답의 민감정보를 콘솔에서 제외', async (context) => {
    const { requestVoid, ApiError } = apiClient
    const records = captureLogs(context)
    const path = '/api/model-settings/providers/nvidia/key'
    const sentinels = {
        token: 'fixture-authorization-token',
        apiKey: 'fixture-request-api-key',
        query: 'fixture-query-value',
        hash: 'fixture-fragment-value',
        detail: 'fixture-upstream-detail',
    }
    const url = 'https://office.example' + path + '?token=' + sentinels.query + '#' + sentinels.hash
    const fetchMock = context.mock.method(globalThis, 'fetch', async () => new Response(
        JSON.stringify({ detail: sentinels.detail }),
        { status: 503 },
    ))

    await assert.rejects(
        requestVoid(url, {
            method: 'PUT',
            action: 'provider-key-update',
            headers: { Authorization: 'Bearer ' + sentinels.token },
            jsonBody: { api_key: sentinels.apiKey },
            fallbackMessage: '요청 실패',
            statusMessages: { 503: '설정 파일 저장 실패' },
        }),
        error => error instanceof ApiError && error.status === 503 &&
            error.message === '설정 파일 저장 실패' && error.detail === sentinels.detail,
    )
    assert.equal(fetchMock.mock.callCount(), 1)
    const [requestUrl, options] = fetchMock.mock.calls[0].arguments
    assert.equal(requestUrl, url)
    assert.equal(options.headers.get('Authorization'), 'Bearer ' + sentinels.token)
    assert.deepEqual(JSON.parse(options.body), { api_key: sentinels.apiKey })

    assert.equal(records.length, 1)
    const [{ level, args: [label, payload] }] = records
    assert.equal(level, 'error')
    assert.equal(label, '[office]')
    assert.deepEqual(
        { event: payload.event, method: payload.method, path: payload.path, status: payload.status },
        { event: 'api_request_failed', method: 'PUT', path, status: 503 },
    )
    for (const value of Object.values(sentinels)) {
        assert.equal(JSON.stringify(records).includes(value), false)
    }
})

test('네트워크 오류는 예외 종류만 기록하고 취소 요청은 오류 로그에서 제외', async (context) => {
    const { requestVoid } = apiClient
    const records = captureLogs(context)
    const networkError = new TypeError('fixture-private-network-error')
    const canceled = new DOMException('fixture-private-abort-detail', 'AbortError')
    const fetchMock = context.mock.method(globalThis, 'fetch', async () => {
        throw networkError
    })
    fetchMock.mock.mockImplementationOnce(async () => {
        throw canceled
    }, 1)

    const options = { fallbackMessage: '요청 실패' }
    await assert.rejects(requestVoid('/api/tasks?token=fixture-network-query', options), error => error === networkError)
    await assert.rejects(requestVoid('/api/tasks', options), error => error === canceled)

    assert.equal(records.length, 1)
    const [{ level, args: [, payload] }] = records
    assert.equal(level, 'error')
    assert.equal(payload.event, 'api_request_error')
    assert.equal(payload.path, '/api/tasks')
    assert.equal(payload.errorCode, 'TypeError')
    for (const value of [networkError.message, canceled.message, 'fixture-network-query']) {
        assert.equal(JSON.stringify(records).includes(value), false)
    }
})
