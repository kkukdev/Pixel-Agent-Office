import './App.css'

import { useCallback, useState } from 'react'

import { AppHeader } from './app/AppHeader'
import { MobileBottomNav } from './app/MobileBottomNav'
import { SectionView } from './app/SectionView'
import { SystemStatusBanners } from './app/SystemStatusBanners'
import { useAppNavigation } from './app/useAppNavigation'
import { useOfficeWorkspaceSync } from './app/useOfficeWorkspaceSync'
import { WorkspaceView } from './app/WorkspaceView'
import type { AccountAuthStatus } from './features/auth/GitHubAccount'
import { ResearchSchedules } from './features/research/ResearchSchedules'
import { ModelSettings } from './features/settings/ModelSettings'
import { TaskDetailDialog } from './features/tasks/TaskDetailDialog'


/**
 * Pixel Agent Office 최상위 애플리케이션 셸 컴포넌트
 *
 * @returns 헤더·본문 섹션·모바일 하단 바·작업 상세 모달을 포함한 루트 UI
 */
function App() {
    const [isGitHubConnected, setIsGitHubConnected] = useState(false)
    const [authStatus, setAuthStatus] = useState<AccountAuthStatus>('loading')
    const [authRetryToken, setAuthRetryToken] = useState(0)

    const {
        activeSection,
        setActiveSection,
        mobileView,
        activeMobileTab,
        openTask,
        taskListRevision,
        taskCommandHeadingRef,
        taskListHeadingRef,
        showTask,
        showRegisteredTask,
        handleMobileTabSelect,
        showSeatCommand,
        jumpToApprovals,
        selectOpenTask,
        dismissOpenTask,
        resetNavigationOnDisconnect,
    } = useAppNavigation()

    const {
        connectionStatus,
        eventRevision,
        taskSummary,
        officeControls,
        setOfficeControls,
        seatOptions,
        selectedSeatId,
        setSelectedSeatId,
        selectedSeat,
        selectedSeatStatus,
        seatSettingsError,
        retrySeatSettings,
        developerStatus,
        liveDeveloperWorkload,
        resetWorkspaceOnDisconnect,
    } = useOfficeWorkspaceSync(isGitHubConnected, taskListRevision)

    const handleGitHubConnectionChange = useCallback((connected: boolean) => {
        setIsGitHubConnected(connected)
        if (!connected) {
            resetNavigationOnDisconnect()
            resetWorkspaceOnDisconnect()
        }
    }, [resetNavigationOnDisconnect, resetWorkspaceOnDisconnect])

    const handleAuthRetry = useCallback(() => {
        setAuthStatus('loading')
        setAuthRetryToken((token) => token + 1)
    }, [])

    return (
        <div className={`app-shell${isGitHubConnected ? ' app-shell--with-bottom-nav' : ''}`}>
            <a className="skip-link" href="#main-content">
                본문으로 건너뛰기
            </a>

            <AppHeader
                activeSection={activeSection}
                onSelectSection={setActiveSection}
                isConnected={isGitHubConnected}
                authRetryToken={authRetryToken}
                onConnectionChange={handleGitHubConnectionChange}
                onAuthStatusChange={setAuthStatus}
                connectionStatus={connectionStatus}
                taskSummary={taskSummary}
                onJumpToApprovals={jumpToApprovals}
            />

            <main id="main-content" className="pixel-agent-office" tabIndex={-1}>
                <SystemStatusBanners
                    isConnected={isGitHubConnected}
                    connectionStatus={connectionStatus}
                    seatSettingsError={seatSettingsError}
                    onRetrySeatSettings={retrySeatSettings}
                    onReloadPage={() => window.location.reload()}
                />

                <WorkspaceView
                    hidden={activeSection !== 'workspace'}
                    isConnected={isGitHubConnected}
                    authStatus={authStatus}
                    onAuthRetry={handleAuthRetry}
                    mobileView={mobileView}
                    seatOptions={seatOptions}
                    selectedSeatId={selectedSeatId}
                    selectedSeat={selectedSeat}
                    selectedSeatStatus={selectedSeatStatus}
                    onSeatSelect={setSelectedSeatId}
                    officeControls={officeControls}
                    onOfficeReady={setOfficeControls}
                    developerStatus={developerStatus}
                    developerWorkload={liveDeveloperWorkload}
                    taskListRevision={eventRevision + taskListRevision}
                    onShowTask={showTask}
                    onCommandRegistered={showRegisteredTask}
                    onShowSeatCommand={showSeatCommand}
                    onJumpToApprovals={jumpToApprovals}
                    taskCommandHeadingRef={taskCommandHeadingRef}
                    taskListHeadingRef={taskListHeadingRef}
                />

                {isGitHubConnected && activeSection === 'schedules' && (
                    <SectionView
                        title="정기 리서치"
                        description="매일 반복되는 기술·보안 조사를 예약하고, 전달 목표 대비 실행 회차와 재시도 이력을 추적합니다."
                    >
                        <ResearchSchedules
                            eventRevision={eventRevision}
                            onOpenTask={showTask}
                        />
                    </SectionView>
                )}

                {isGitHubConnected && activeSection === 'models' && (
                    <SectionView
                        title="공급자 및 모델 설정"
                        description="LLM 공급자 API 키를 안전하게 등록·검증하고 역할별 주/예비 모델과 동시 실행 한도를 관리합니다."
                    >
                        <ModelSettings />
                    </SectionView>
                )}
            </main>

            {isGitHubConnected && (
                <MobileBottomNav
                    activeTab={activeMobileTab}
                    approvalCount={taskSummary?.awaitingDecision ?? 0}
                    runningCount={taskSummary?.running ?? 0}
                    onSelectTab={handleMobileTabSelect}
                />
            )}

            {isGitHubConnected && openTask && (
                <TaskDetailDialog
                    taskId={openTask.taskId}
                    trigger={openTask.trigger}
                    fallbackFocusRef={taskListHeadingRef}
                    eventRevision={eventRevision}
                    onSelectTask={selectOpenTask}
                    onDismiss={dismissOpenTask}
                />
            )}
        </div>
    )
}

export default App
