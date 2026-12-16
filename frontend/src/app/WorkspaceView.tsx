import { useCallback, useState, type RefObject } from 'react'

import type { DeveloperSeatStatus, OfficeControls } from '../engine/world/createOfficeLayout'
import type { OfficeSeatOption, OfficeSeatVisualStatus } from '../engine/world/officeSeat'
import type { AccountAuthStatus } from '../features/auth/GitHubAccount'
import { OnboardingCard } from '../features/auth/OnboardingCard'
import { MobileSeatSheet } from '../features/office/MobileSeatSheet'
import { TaskDispatchPanel, type DispatchTab } from '../features/tasks/TaskDispatchPanel'
import { TaskList } from '../features/tasks/TaskList'
import { Panel } from '../shared/ui'
import { OfficeStagePanel } from './OfficeStagePanel'
import './WorkspaceView.css'


export type MobileView = 'office' | 'dashboard'

export interface DeveloperWorkload {
    queued: number
    running: number
}

interface WorkspaceViewProps {
    hidden: boolean
    isConnected: boolean
    authStatus: AccountAuthStatus
    onAuthRetry: () => void
    mobileView: MobileView
    seatOptions: OfficeSeatOption[]
    selectedSeatId: string | null
    selectedSeat: OfficeSeatOption | undefined
    selectedSeatStatus: OfficeSeatVisualStatus
    onSeatSelect: (seatId: string | null) => void
    officeControls: OfficeControls | null
    onOfficeReady: (controls: OfficeControls) => void
    developerStatus: DeveloperSeatStatus
    developerWorkload: DeveloperWorkload | null
    taskListRevision: number
    onShowTask: (taskId: string, trigger: HTMLElement) => void
    onCommandRegistered: (taskId: string) => void
    onShowSeatCommand: () => void
    onJumpToApprovals: () => void
    taskCommandHeadingRef: RefObject<HTMLHeadingElement | null>
    taskListHeadingRef: RefObject<HTMLHeadingElement | null>
}


/**
 * 픽셀 오피스 스테이지와 우측 작업 지시·목록 도크(미로그인 시 온보딩 카드)를 조합하는 메인 워크스페이스
 *
 * @param props 인증·좌석·작업량·내비게이션 상태 및 액션 콜백
 * @returns 워크스페이스 그리드 및 모바일 좌석 시트 JSX 요소
 */
export function WorkspaceView({
    hidden,
    isConnected,
    authStatus,
    onAuthRetry,
    mobileView,
    seatOptions,
    selectedSeatId,
    selectedSeat,
    selectedSeatStatus,
    onSeatSelect,
    officeControls,
    onOfficeReady,
    developerStatus,
    developerWorkload,
    taskListRevision,
    onShowTask,
    onCommandRegistered,
    onShowSeatCommand,
    onJumpToApprovals,
    taskCommandHeadingRef,
    taskListHeadingRef,
}: WorkspaceViewProps) {
    const [dispatchTab, setDispatchTab] = useState<DispatchTab>('command')
    const [mobileSheetOpen, setMobileSheetOpen] = useState(false)

    const handleCanvasSeatSelect = useCallback((seatId: string) => {
        onSeatSelect(seatId)
        setDispatchTab('command')
        setMobileSheetOpen(true)
    }, [onSeatSelect])

    return (
        <div hidden={hidden}>
            <div
                className={`workspace-grid${isConnected ? '' : ' workspace-grid--onboarding'}`}
                data-mobile-view={isConnected ? mobileView : 'all'}
            >
                <OfficeStagePanel
                    isConnected={isConnected}
                    seatOptions={seatOptions}
                    officeControls={officeControls}
                    developerStatus={developerStatus}
                    developerWorkload={developerWorkload}
                    onSeatSelect={handleCanvasSeatSelect}
                    onOfficeReady={onOfficeReady}
                />

                {isConnected ? (
                    <div id="task-dashboard" className="workspace-dock">
                        <TaskDispatchPanel
                            activeTab={dispatchTab}
                            onTabChange={setDispatchTab}
                            seatOptions={seatOptions}
                            selectedSeatId={selectedSeatId}
                            selectedSeat={selectedSeat}
                            onSeatSelect={onSeatSelect}
                            onTaskRegistered={onCommandRegistered}
                            headingRef={taskCommandHeadingRef}
                            onJumpToTaskList={() => taskListHeadingRef.current?.focus()}
                        />

                        <Panel
                            className="workspace-dock-list"
                            title="작업 목록"
                            titleId="task-list-title"
                            titleRef={taskListHeadingRef}
                            titleTabIndex={-1}
                        >
                            <TaskList
                                eventRevision={taskListRevision}
                                onOpenTask={onShowTask}
                            />
                        </Panel>
                    </div>
                ) : (
                    <OnboardingCard authStatus={authStatus} onRetryCheck={onAuthRetry} />
                )}
            </div>

            {!hidden && isConnected && mobileView === 'office' && mobileSheetOpen && selectedSeat && (
                <MobileSeatSheet
                    seat={selectedSeat}
                    seatStatus={selectedSeatStatus}
                    onDispatchCommand={() => {
                        setDispatchTab('command')
                        setMobileSheetOpen(false)
                        onShowSeatCommand()
                    }}
                    onOpenApprovals={() => {
                        setMobileSheetOpen(false)
                        onJumpToApprovals()
                    }}
                    onDismiss={() => setMobileSheetOpen(false)}
                />
            )}
        </div>
    )
}
