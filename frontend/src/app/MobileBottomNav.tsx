import type { MobileNavTab } from './appTypes'
import './MobileBottomNav.css'


export type { MobileNavTab }

interface MobileBottomNavProps {
    activeTab: MobileNavTab
    approvalCount: number
    runningCount: number
    onSelectTab: (tab: MobileNavTab) => void
}


function NavIcon({ tab }: { tab: MobileNavTab }) {
    switch (tab) {
        case 'office':
            return (
                <svg className="mobile-bottom-nav-icon" viewBox="0 0 16 16" shapeRendering="crispEdges" aria-hidden="true">
                    <rect x="2" y="2" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="1.5" />
                    <rect x="4" y="4" width="3" height="3" fill="currentColor" />
                    <rect x="9" y="4" width="3" height="3" fill="currentColor" />
                    <rect x="4" y="9" width="3" height="3" fill="currentColor" />
                    <rect x="9" y="9" width="3" height="3" fill="currentColor" />
                </svg>
            )
        case 'tasks':
            return (
                <svg className="mobile-bottom-nav-icon" viewBox="0 0 16 16" shapeRendering="crispEdges" aria-hidden="true">
                    <rect x="2" y="3" width="2" height="2" fill="currentColor" />
                    <rect x="6" y="3" width="8" height="2" fill="currentColor" />
                    <rect x="2" y="7" width="2" height="2" fill="currentColor" />
                    <rect x="6" y="7" width="8" height="2" fill="currentColor" />
                    <rect x="2" y="11" width="2" height="2" fill="currentColor" />
                    <rect x="6" y="11" width="6" height="2" fill="currentColor" />
                </svg>
            )
        case 'schedules':
            return (
                <svg className="mobile-bottom-nav-icon" viewBox="0 0 16 16" shapeRendering="crispEdges" aria-hidden="true">
                    <rect x="2" y="3" width="12" height="11" fill="none" stroke="currentColor" strokeWidth="1.5" />
                    <rect x="4" y="1" width="2" height="3" fill="currentColor" />
                    <rect x="10" y="1" width="2" height="3" fill="currentColor" />
                    <rect x="2" y="6" width="12" height="1.5" fill="currentColor" />
                    <rect x="5" y="9" width="2" height="2" fill="currentColor" />
                    <rect x="9" y="9" width="2" height="2" fill="currentColor" />
                </svg>
            )
        case 'models':
            return (
                <svg className="mobile-bottom-nav-icon" viewBox="0 0 16 16" shapeRendering="crispEdges" aria-hidden="true">
                    <rect x="2" y="3" width="12" height="2" fill="currentColor" />
                    <rect x="5" y="2" width="2" height="4" fill="currentColor" />
                    <rect x="2" y="7" width="12" height="2" fill="currentColor" />
                    <rect x="10" y="6" width="2" height="4" fill="currentColor" />
                    <rect x="2" y="11" width="12" height="2" fill="currentColor" />
                    <rect x="6" y="10" width="2" height="4" fill="currentColor" />
                </svg>
            )
    }
}

const NAV_ITEMS: readonly { tab: MobileNavTab; label: string }[] = [
    { tab: 'office', label: '오피스' },
    { tab: 'tasks', label: '작업' },
    { tab: 'schedules', label: '리서치' },
    { tab: 'models', label: '설정' },
]


/**
 * 모바일 뷰포트 하단에 고정되어 오피스·작업·리서치·설정 탭 전환과 승인/실행 배지를 표시하는 내비게이션 바
 *
 * @param props 활성 탭·승인 대기 건수·실행 중 건수 및 탭 선택 콜백
 * @returns 모바일 하단 내비게이션 요소
 */
export function MobileBottomNav({
    activeTab,
    approvalCount,
    runningCount,
    onSelectTab,
}: MobileBottomNavProps) {
    return (
        <nav className="mobile-bottom-nav" aria-label="모바일 하단 메뉴">
            {NAV_ITEMS.map(({ tab, label }) => {
                const isCurrent = activeTab === tab
                const showApprovalBadge = tab === 'tasks' && approvalCount > 0
                const showRunningDot = tab === 'tasks' && !showApprovalBadge && runningCount > 0

                return (
                    <button
                        key={tab}
                        type="button"
                        className="mobile-bottom-nav-item"
                        aria-current={isCurrent ? 'page' : undefined}
                        aria-label={
                            showApprovalBadge
                                ? `${label} (승인 대기 ${approvalCount}건)`
                                : label
                        }
                        onClick={() => onSelectTab(tab)}
                    >
                        <NavIcon tab={tab} />
                        <span>{label}</span>
                        {showApprovalBadge && (
                            <span className="mobile-bottom-nav-badge" aria-hidden="true">
                                {approvalCount > 99 ? '99+' : approvalCount}
                            </span>
                        )}
                        {showRunningDot && (
                            <span className="mobile-bottom-nav-dot" aria-hidden="true" />
                        )}
                    </button>
                )
            })}
        </nav>
    )
}
