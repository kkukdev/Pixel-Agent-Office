import { useCallback, useState, type RefObject } from 'react'

import type { DeveloperSeatStatus, OfficeControls } from '../engine/world/createOfficeLayout'
import {
    OFFICE_UPPER_CENTER_SEAT_ID,
    type OfficeSeatOption,
    type OfficeSeatVisualStatus,
} from '../engine/world/officeSeat'
import type { AccountAuthStatus } from '../features/auth/GitHubAccount'
import { OnboardingCard } from '../features/auth/OnboardingCard'
import { MobileSeatSheet } from '../features/office/MobileSeatSheet'
import { OfficeCanvas } from '../features/office/OfficeCanvas'
import { TaskDispatchPanel, type DispatchTab } from '../features/tasks/TaskDispatchPanel'
import { TaskList } from '../features/tasks/TaskList'
import { Badge, Button, Panel, type BadgeTone } from '../shared/ui'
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


const developerBadgeTone: Record<DeveloperSeatStatus, BadgeTone> = {
    running: 'success',
    queued: 'warning',
    idle: 'neutral',
    unknown: 'neutral',
}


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

    const developerStatusText = developerStatus !== 'unknown' && developerWorkload
        ? `Developer · 실행 ${developerWorkload.running} · 대기 ${developerWorkload.queued}`
        : 'Developer 상태 미확인'

    return (
        <div hidden={hidden}>
            <div
                className={`workspace-grid${isConnected ? '' : ' workspace-grid--onboarding'}`}
                data-mobile-view={isConnected ? mobileView : 'all'}
            >
                <Panel
                    id="office-view"
                    className="workspace-stage-panel"
                    title={isConnected ? '픽셀 오피스' : '오피스 미리보기'}
                    titleId="office-title"
                    subtitle="15석 실시간 에이전트 작업 공간"
                    actions={
                        isConnected ? (
                            <Badge
                                tone={developerBadgeTone[developerStatus]}
                                dot
                                pulse={developerStatus === 'running'}
                                mono
                                role="status"
                            >
                                {developerStatusText}
                            </Badge>
                        ) : (
                            <Badge tone="brand">15 Seats</Badge>
                        )
                    }
                >
                    <OfficeCanvas
                        onSeatSelect={handleCanvasSeatSelect}
                        onOfficeReady={onOfficeReady}
                    />

                    <div className="workspace-stage-footer">
                        <span className="workspace-stage-hint">
                            좌석 클릭·탭으로 담당자 선택 · 휠/핀치 또는 우측 하단 HUD로 확대·이동
                        </span>
                        <div className="workspace-stage-actions">
                            <Button
                                variant="ghost"
                                size="sm"
                                disabled={
                                    !officeControls?.playMovementDemo
                                    || !seatOptions.some(({ id }) => id === OFFICE_UPPER_CENTER_SEAT_ID)
                                }
                                onClick={() => officeControls?.playMovementDemo?.()}
                            >
                                이동 시연
                            </Button>
                        </div>
                    </div>
                </Panel>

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
