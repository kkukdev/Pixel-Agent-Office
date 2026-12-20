import { useEffect, useRef, useState } from 'react'
import Markdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'

import { AlertBanner, Badge, Button, Tabs, type TabOption } from '../../shared/ui'
import {
    formatSearchStopReasonLabel,
    formatSearchTraceSummary,
    type TaskSearchTrace,
} from '../reviews/reviewTaskValidation'
import { extractResultSources } from './resultSources'
import './TaskResultViewer.css'


type ViewMode = 'rendered' | 'raw'

const viewModeOptions: readonly TabOption<ViewMode>[] = [
    { value: 'rendered', label: '읽기 모드' },
    { value: 'raw', label: '원문 보기' },
]


/**
 * 마크다운 링크·이미지 URL의 스킴을 검증해 안전한 내부 경로 및 HTTP/HTTPS/mailto만 허용
 *
 * @param url 검증할 원본 URL 문자열
 * @returns 정규화된 안전한 URL 또는 차단 시 빈 문자열
 */
function sanitizeUrl(url: string): string {
    const trimmed = url.trim()
    if (!trimmed) return ''
    if (trimmed.startsWith('#') || (trimmed.startsWith('/') && !trimmed.startsWith('//'))) {
        return trimmed
    }

    try {
        const parsed = new URL(trimmed)
        if (parsed.protocol === 'https:' || parsed.protocol === 'http:' || parsed.protocol === 'mailto:') {
            return parsed.href
        }
    } catch {
        return ''
    }
    return ''
}

const markdownComponents: Components = {
    a({ href, children }) {
        const safeHref = href ? sanitizeUrl(href) : ''
        if (!safeHref) return <span>{children}</span>
        const isInternalHash = safeHref.startsWith('#')
        return (
            <a
                href={safeHref}
                target={isInternalHash ? undefined : '_blank'}
                rel={isInternalHash ? undefined : 'noopener noreferrer'}
            >
                {children}
            </a>
        )
    },
    img({ src, alt }) {
        const safeSrc = src ? sanitizeUrl(src) : ''
        if (!safeSrc || !safeSrc.startsWith('https://')) {
            return alt ? <span>{alt}</span> : null
        }
        return (
            <img
                src={safeSrc}
                alt={alt ?? ''}
                loading="lazy"
                referrerPolicy="no-referrer"
                style={{ maxWidth: '100%', height: 'auto' }}
            />
        )
    },
    table({ children }) {
        return (
            <div className="task-result-table-wrap">
                <table>{children}</table>
            </div>
        )
    },
}


/**
 * 작업 결과 마크다운을 안전한 읽기 모드·원문 보기 전환과 클립보드 복사로 제공하는 뷰어
 *
 * @param props 표시할 결과 마크다운 원문 문자열과 선택적 웹 검색 조사 과정 요약
 * @returns 작업 결과 뷰어 섹션 JSX 요소
 */
export function TaskResultViewer({
    markdown,
    searchTrace,
}: {
    markdown: string
    searchTrace?: TaskSearchTrace | null
}) {
    const [viewMode, setViewMode] = useState<ViewMode>('rendered')
    const [copyStatus, setCopyStatus] = useState<'idle' | 'copied' | 'error'>('idle')
    const resetTimerRef = useRef<number | undefined>(undefined)

    useEffect(() => () => window.clearTimeout(resetTimerRef.current), [])

    async function copyMarkdown() {
        window.clearTimeout(resetTimerRef.current)
        try {
            if (!navigator.clipboard?.writeText) {
                throw new Error('클립보드 복사를 지원하지 않는 환경입니다.')
            }
            await navigator.clipboard.writeText(markdown)
            setCopyStatus('copied')
        } catch {
            setCopyStatus('error')
        } finally {
            resetTimerRef.current = window.setTimeout(() => setCopyStatus('idle'), 2200)
        }
    }

    const { bodyMarkdown, sources } = extractResultSources(markdown)
    const traceSummary = searchTrace ? formatSearchTraceSummary(searchTrace) : null
    const showTraceBar = Boolean(searchTrace && searchTrace.status === 'searched' && searchTrace.rounds.length > 0)

    return (
        <section className="task-result-viewer" aria-labelledby="task-result-heading">
            <header className="task-result-header">
                <div className="task-result-title-group">
                    <h3 id="task-result-heading" className="task-result-title">작업 결과</h3>
                    {traceSummary && searchTrace?.status === 'searched' ? (
                        <Badge tone="creative" mono>{traceSummary}</Badge>
                    ) : sources.length > 0 && (
                        <Badge tone="creative" mono>웹 검색 출처 {sources.length}건</Badge>
                    )}
                </div>
                <div className="task-result-controls">
                    <Tabs
                        variant="segmented"
                        ariaLabel="결과 표시 방식"
                        options={viewModeOptions}
                        value={viewMode}
                        onChange={setViewMode}
                    />
                    <Button
                        variant="secondary"
                        size="sm"
                        onClick={() => void copyMarkdown()}
                    >
                        {copyStatus === 'copied' ? '복사됨' : '원문 복사'}
                    </Button>
                </div>
            </header>

            {showTraceBar && searchTrace && (
                <div className="task-result-trace-bar" aria-label="웹 검색 조사 과정 요약">
                    <span className="task-result-trace-heading">
                        조사 과정 · {formatSearchStopReasonLabel(searchTrace.stop_reason)}
                    </span>
                    <ul className="task-result-trace-rounds">
                        {searchTrace.rounds.map((round) => (
                            <li key={round.round_number} className="task-result-trace-round">
                                {round.round_number}회전: 쿼리 {round.query_count}건
                                {round.extracted_count > 0 ? ` · 본문 ${round.extracted_count}건` : ''}
                            </li>
                        ))}
                    </ul>
                </div>
            )}

            <div className="task-result-body">
                {viewMode === 'rendered' ? (
                    <>
                        {bodyMarkdown && (
                            <div className="task-result-markdown">
                                <Markdown
                                    remarkPlugins={[remarkGfm]}
                                    urlTransform={sanitizeUrl}
                                    components={markdownComponents}
                                >
                                    {bodyMarkdown}
                                </Markdown>
                            </div>
                        )}
                        {sources.length > 0 && (
                            <aside className="task-result-sources" aria-label="웹 검색 참고 출처">
                                <header className="task-result-sources-header">
                                    <h4 className="task-result-sources-title">참고 출처</h4>
                                    <span className="task-result-sources-count">{sources.length}개 링크</span>
                                </header>
                                <ul className="task-result-sources-list">
                                    {sources.map((source) => (
                                        <li key={source.url} className="task-result-source-item">
                                            <a
                                                href={source.url}
                                                target="_blank"
                                                rel="noopener noreferrer"
                                                className="task-result-source-link"
                                            >
                                                <span className="task-result-source-title">{source.title}</span>
                                                <span className="task-result-source-host">{source.hostname} ↗</span>
                                            </a>
                                        </li>
                                    ))}
                                </ul>
                            </aside>
                        )}
                    </>
                ) : (
                    <pre className="task-result-raw">{markdown}</pre>
                )}
            </div>

            {copyStatus === 'error' && (
                <div className="task-result-copy-feedback">
                    <AlertBanner tone="warning" compact>
                        클립보드에 복사하지 못했습니다. 원문 보기에서 직접 복사해 주세요.
                    </AlertBanner>
                </div>
            )}
        </section>
    )
}
