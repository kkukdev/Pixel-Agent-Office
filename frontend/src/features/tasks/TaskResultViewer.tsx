import { useEffect, useRef, useState } from 'react'
import Markdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'

import { AlertBanner, Button, Tabs, type TabOption } from '../../shared/ui'
import './TaskResultViewer.css'


type ViewMode = 'rendered' | 'raw'

const viewModeOptions: readonly TabOption<ViewMode>[] = [
    { value: 'rendered', label: '읽기 모드' },
    { value: 'raw', label: '원문 보기' },
]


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


export function TaskResultViewer({ markdown }: { markdown: string }) {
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

    return (
        <section className="task-result-viewer" aria-labelledby="task-result-heading">
            <header className="task-result-header">
                <h3 id="task-result-heading" className="task-result-title">작업 결과</h3>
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

            <div className="task-result-body">
                {viewMode === 'rendered' ? (
                    <div className="task-result-markdown">
                        <Markdown
                            remarkPlugins={[remarkGfm]}
                            urlTransform={sanitizeUrl}
                            components={markdownComponents}
                        >
                            {markdown}
                        </Markdown>
                    </div>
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
