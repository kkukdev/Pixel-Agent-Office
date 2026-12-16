import { GitHubAccount, type AccountAuthStatus } from '../features/auth/GitHubAccount'
import type { TaskSummaryCounts } from '../features/tasks/useTaskSummaryCounts'
import type { ConnectionStatus } from '../shared/api/useTaskEvents'
import { Badge, Tabs, type BadgeTone, type TabOption } from '../shared/ui'
import './AppHeader.css'


export type AppSection = 'workspace' | 'schedules' | 'models'

interface AppHeaderProps {
    activeSection: AppSection
    onSelectSection: (section: AppSection) => void
    isConnected: boolean
    authRetryToken: number
    onConnectionChange: (connected: boolean) => void
    onAuthStatusChange: (status: AccountAuthStatus) => void
    connectionStatus: ConnectionStatus
    taskSummary: TaskSummaryCounts | null
    onJumpToApprovals: () => void
}


const sseBadgeConfig: Record<ConnectionStatus, { label: string; tone: BadgeTone; pulse: boolean }> = {
    connected: { label: 'SSE LIVE', tone: 'success', pulse: true },
    connecting: { label: 'SSE 연결 중', tone: 'creative', pulse: false },
    reconnecting: { label: 'SSE 재연결 중', tone: 'warning', pulse: true },
    disconnected: { label: 'SSE 끊김', tone: 'danger', pulse: false },
}


function PixelOfficeEmblem() {
    return (
        <svg
            className="app-header-emblem"
            viewBox="0 0 16 16"
            shapeRendering="crispEdges"
            aria-hidden="true"
        >
            <rect x="0" y="0" width="16" height="16" fill="#142430" />
            <rect x="0" y="0" width="16" height="1" fill="#345B78" />
            <rect x="0" y="15" width="16" height="1" fill="#345B78" />
            <rect x="0" y="0" width="1" height="16" fill="#345B78" />
            <rect x="15" y="0" width="1" height="16" fill="#345B78" />
            {/* 모니터 */}
            <rect x="4" y="3" width="8" height="5" fill="#8FB5D0" />
            <rect x="5" y="4" width="6" height="3" fill="#121A22" />
            <rect x="6" y="5" width="2" height="1" fill="#6C9FA5" />
            <rect x="9" y="5" width="1" height="1" fill="#4ADE80" />
            <rect x="7" y="8" width="2" height="1" fill="#648DAA" />
            {/* 책상 */}
            <rect x="2" y="9" width="12" height="2" fill="#BC956F" />
            <rect x="3" y="11" width="2" height="3" fill="#6E5238" />
            <rect x="11" y="11" width="2" height="3" fill="#6E5238" />
        </svg>
    )
}


/**
 * 브랜드 헤더·상단 섹션 내비게이션·SSE 연결 배지·작업 요약 및 GitHub 계정 영역을 렌더링하는 상단 바
 *
 * @param props 활성 섹션·인증 상태·SSE 상태·작업 요약 및 섹션/승인 이동 콜백
 * @returns 애플리케이션 상단 헤더 요소
 */
export function AppHeader({
    activeSection,
    onSelectSection,
    isConnected,
    authRetryToken,
    onConnectionChange,
    onAuthStatusChange,
    connectionStatus,
    taskSummary,
    onJumpToApprovals,
}: AppHeaderProps) {
    const sseInfo = sseBadgeConfig[connectionStatus]
    const approvalCount = taskSummary?.awaitingDecision ?? 0

    const navOptions: TabOption<AppSection>[] = [
        {
            value: 'workspace',
            label: '워크스페이스',
            badge: approvalCount > 0 ? approvalCount : undefined,
            badgeTone: approvalCount > 0 ? 'warning' : 'default',
        },
        { value: 'schedules', label: '정기 리서치' },
        { value: 'models', label: '모델 설정' },
    ]

    return (
        <header className="app-header">
            <div className="app-header-inner">
                <div className="app-header-left">
                    <div className="app-header-brand">
                        <PixelOfficeEmblem />
                        <h1 className="app-header-brand-title">PIXEL AGENT OFFICE</h1>
                    </div>

                    {isConnected && (
                        <nav className="app-header-nav" aria-label="주요 화면">
                            <Tabs
                                variant="underline"
                                ariaLabel="주요 화면"
                                options={navOptions}
                                value={activeSection}
                                onChange={onSelectSection}
                            />
                        </nav>
                    )}
                </div>

                <div className="app-header-right">
                    {isConnected && (
                        <>
                            <Badge
                                tone={sseInfo.tone}
                                dot
                                pulse={sseInfo.pulse}
                                mono
                                role="status"
                                aria-label={`실시간 이벤트 연결 상태: ${sseInfo.label}`}
                            >
                                {sseInfo.label}
                            </Badge>

                            {taskSummary && (
                                <div className="app-header-metrics" aria-label="작업 현황 요약">
                                    <span className="app-header-metric">
                                        <span
                                            className={`app-header-metric-dot${taskSummary.running > 0 ? ' app-header-metric-dot--running' : ''}`}
                                            aria-hidden="true"
                                        />
                                        실행 {taskSummary.running}
                                    </span>
                                    <span className="app-header-metric-sep" aria-hidden="true">·</span>
                                    <span className="app-header-metric">대기 {taskSummary.queued}</span>
                                    {approvalCount > 0 && (
                                        <>
                                            <span className="app-header-metric-sep" aria-hidden="true">·</span>
                                            <button
                                                type="button"
                                                className="app-header-approval-jump"
                                                onClick={onJumpToApprovals}
                                            >
                                                승인 대기 {approvalCount}
                                            </button>
                                        </>
                                    )}
                                </div>
                            )}
                        </>
                    )}

                    <GitHubAccount
                        key={authRetryToken}
                        onConnectionChange={onConnectionChange}
                        onAuthStatusChange={onAuthStatusChange}
                    />
                </div>
            </div>
        </header>
    )
}
