export interface ResultSourceLink {
    title: string
    url: string
    hostname: string
}

const SOURCE_SECTION_HEADING = /^##\s+참고\s+출처\s*$/
const SOURCE_LINK_LINE = /^-\s+\[((?:\\.|[^\]])+)\]\((https?:\/\/[^\s)]+)\)\s*$/


/**
 * 마크다운 링크·이미지 URL의 스킴을 검증해 안전한 내부 경로 및 HTTP/HTTPS/mailto만 허용
 *
 * @param url 검증할 원본 URL 문자열
 * @returns 정규화된 안전한 URL 또는 차단 시 빈 문자열
 */
export function sanitizeResultUrl(url: string): string {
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


/**
 * 마크다운 링크 라벨의 백슬래시 이스케이프 해제
 *
 * @param rawLabel 이스케이프된 원본 마크다운 링크 라벨
 * @returns 사용자 표시용 라벨 문자열
 */
function unescapeMarkdownLabel(rawLabel: string): string {
    return rawLabel.replace(/\\([\\[\]])/g, '$1').trim()
}


/**
 * 결과 마크다운 하단의 `## 참고 출처` 링크 목록을 안전하게 분리해 본문과 출처 배열로 반환
 *
 * @param markdown 전체 작업 결과 마크다운
 * @returns 본문 마크다운과 검증된 외부 출처 링크 목록
 */
export function extractResultSources(markdown: string): {
    bodyMarkdown: string
    sources: ResultSourceLink[]
} {
    const lines = markdown.split(/\r?\n/)
    let headingIndex = -1
    for (let index = lines.length - 1; index >= 0; index -= 1) {
        if (SOURCE_SECTION_HEADING.test(lines[index].trim())) {
            headingIndex = index
            break
        }
    }
    if (headingIndex === -1) {
        return { bodyMarkdown: markdown, sources: [] }
    }

    const sources: ResultSourceLink[] = []
    for (let index = headingIndex + 1; index < lines.length; index += 1) {
        const line = lines[index].trim()
        if (!line) continue
        const match = SOURCE_LINK_LINE.exec(line)
        if (!match) {
            return { bodyMarkdown: markdown, sources: [] }
        }
        const safeHref = sanitizeResultUrl(match[2])
        if (!safeHref || (!safeHref.startsWith('https://') && !safeHref.startsWith('http://'))) {
            return { bodyMarkdown: markdown, sources: [] }
        }
        let hostname = safeHref
        try {
            hostname = new URL(safeHref).hostname.replace(/^www\./, '')
        } catch {
            hostname = safeHref
        }
        const title = unescapeMarkdownLabel(match[1]) || hostname
        sources.push({ title, url: safeHref, hostname })
    }

    if (sources.length === 0) {
        return { bodyMarkdown: markdown, sources: [] }
    }
    const bodyMarkdown = lines.slice(0, headingIndex).join('\n').trimEnd()
    return { bodyMarkdown, sources }
}
