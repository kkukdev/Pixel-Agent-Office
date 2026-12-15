import './App.css'

import { useState, useEffect, useCallback, useMemo, useRef } from 'react'

import { AppHeader, type AppSection } from './app/AppHeader'
import { MobileBottomNav, type MobileNavTab } from './app/MobileBottomNav'
import { SectionView } from './app/SectionView'
import { SystemStatusBanners } from './app/SystemStatusBanners'
import { WorkspaceView, type DeveloperWorkload, type MobileView } from './app/WorkspaceView'
import type { AccountAuthStatus } from './features/auth/GitHubAccount'
import { loadOfficeSeatAssignments } from './features/office/loadOfficeSeatAssignments'
import { ResearchSchedules } from './features/research/ResearchSchedules'
import { ModelSettings } from './features/settings/ModelSettings'
import { TaskDetailDialog } from './features/tasks/TaskDetailDialog'
import { useTaskSummaryCounts } from './features/tasks/useTaskSummaryCounts'

import type { OfficeControls, DeveloperSeatStatus } from './engine/world/createOfficeLayout'
import type { OfficeSeatOption, OfficeSeatVisualStatus } from './engine/world/officeSeat'
import { useTaskEvents } from './shared/api/useTaskEvents'


type OpenTask = { taskId: string; trigger: HTMLElement | null }


function App() {
    const [activeSection, setActiveSection] = useState<AppSection>('workspace')
    const [selectedSeatId, setSelectedSeatId] = useState<string | null>(null)
    const [officeControls, setOfficeControls] = useState<OfficeControls | null>(null)
    const [configuredSeats, setConfiguredSeats] = useState<OfficeSeatOption[] | null>(null)
    const [seatSettingsError, setSeatSettingsError] = useState('')
    const [seatSettingsRetry, setSeatSettingsRetry] = useState(0)
    const [isGitHubConnected, setIsGitHubConnected] = useState(false)
    const [authStatus, setAuthStatus] = useState<AccountAuthStatus>('loading')
    const [authRetryToken, setAuthRetryToken] = useState(0)
    const [openTask, setOpenTask] = useState<OpenTask | null>(null)
    const [taskListRevision, setTaskListRevision] = useState(0)
    const [developerWorkload, setDeveloperWorkload] = useState<DeveloperWorkload | null>(null)
    const [mobileView, setMobileView] = useState<MobileView>('office')
    const taskCommandHeadingRef = useRef<HTMLHeadingElement>(null)
    const taskListHeadingRef = useRef<HTMLHeadingElement>(null)

    const { connectionStatus, eventRevision } = useTaskEvents(isGitHubConnected)
    const taskSummary = useTaskSummaryCounts(isGitHubConnected, eventRevision + taskListRevision)
    const seatOptions = configuredSeats ?? officeControls?.seatOptions ?? []
    const selectedSeat = seatOptions.find(({ id }) => id === selectedSeatId)

    const handleGitHubConnectionChange = useCallback((connected: boolean) => {
        setIsGitHubConnected(connected)
        if (!connected) {
            setActiveSection('workspace')
            setOpenTask(null)
            setConfiguredSeats(null)
            setSeatSettingsError('')
            setDeveloperWorkload(null)
        }
    }, [])

    const handleAuthRetry = useCallback(() => {
        setAuthStatus('loading')
        setAuthRetryToken((token) => token + 1)
    }, [])

    function showTask(taskId: string, trigger: HTMLElement) {
        setMobileView('dashboard')
        setOpenTask({ taskId, trigger })
    }

    function showRegisteredTask(taskId: string) {
        const focused = document.activeElement
        const trigger = focused instanceof HTMLElement && focused !== document.body ? focused : null
        setTaskListRevision((revision) => revision + 1)
        setMobileView('dashboard')
        setOpenTask({ taskId, trigger })
    }

    function handleMobileTabSelect(tab: MobileNavTab) {
        if (tab === 'office') {
            setActiveSection('workspace')
            setMobileView('office')
        } else if (tab === 'tasks') {
            setActiveSection('workspace')
            setMobileView('dashboard')
        } else if (tab === 'schedules') {
            setActiveSection('schedules')
        } else {
            setActiveSection('models')
        }
        window.scrollTo(0, 0)
    }

    function showSeatCommand() {
        setActiveSection('workspace')
        setMobileView('dashboard')
        window.requestAnimationFrame(() => taskCommandHeadingRef.current?.focus())
    }

    function jumpToApprovals() {
        setActiveSection('workspace')
        setMobileView('dashboard')
        window.requestAnimationFrame(() => taskListHeadingRef.current?.focus())
    }

    useEffect(() => {
        if (!officeControls) return

        if (!isGitHubConnected) {
            officeControls.applySeatAssignments(null)
            return
        }

        const controls = officeControls
        const controller = new AbortController()

        async function loadSeatSettings() {
            try {
                const assignments = await loadOfficeSeatAssignments(controller.signal)
                if (controller.signal.aborted) return

                const options = controls.applySeatAssignments(assignments)
                setConfiguredSeats(options)
                setSelectedSeatId((current) => assignments.has(current ?? '') ? current : null)
                setSeatSettingsError('')
            } catch (error) {
                if (controller.signal.aborted) return

                setSeatSettingsError(
                    error instanceof Error ? error.message : '좌석 설정을 조회하지 못했습니다.',
                )
            }
        }

        void loadSeatSettings()
        return () => controller.abort()
    }, [isGitHubConnected, officeControls, seatSettingsRetry, eventRevision])

    useEffect(() => {
        if (!isGitHubConnected || connectionStatus !== 'connected') {
            return
        }

        const controller = new AbortController()

        async function loadDeveloperStatus() {
            try {
                const response = await fetch('/api/office/developer-status', {
                    signal: controller.signal,
                    cache: 'no-store',
                })

                if (!response.ok) throw new Error('Developer 상태 조회 실패')

                const workload: DeveloperWorkload = await response.json()
                if (
                    !workload
                    || !Number.isSafeInteger(workload.queued)
                    || !Number.isSafeInteger(workload.running)
                    || workload.queued < 0
                    || workload.running < 0
                ) {
                    throw new Error('Developer 상태 응답 형식 오류')
                }

                if (!controller.signal.aborted) setDeveloperWorkload(workload)
            } catch {
                if (!controller.signal.aborted) setDeveloperWorkload(null)
            }
        }

        void loadDeveloperStatus()
        return () => controller.abort()
    }, [isGitHubConnected, connectionStatus, eventRevision])

    const liveDeveloperWorkload = isGitHubConnected && connectionStatus === 'connected'
        ? developerWorkload
        : null

    let developerStatus: DeveloperSeatStatus = 'unknown'

    if (liveDeveloperWorkload) {
        if (liveDeveloperWorkload.running > 0) developerStatus = 'running'
        else if (liveDeveloperWorkload.queued > 0) developerStatus = 'queued'
        else developerStatus = 'idle'
    }

    const roleStatuses = useMemo(() => {
        const statuses = new Map<string, OfficeSeatVisualStatus>()
        if (isGitHubConnected && connectionStatus === 'connected') {
            if (developerStatus === 'running') {
                statuses.set('developer', 'running')
            } else if (developerStatus === 'queued') {
                statuses.set('developer', 'queued')
            }

            for (const roleId of taskSummary?.awaitingRoles ?? []) {
                statuses.set(roleId, 'waiting_approval')
            }
        }
        return statuses
    }, [isGitHubConnected, connectionStatus, developerStatus, taskSummary])

    useEffect(() => {
        officeControls?.setRoleStatuses(roleStatuses)
    }, [officeControls, roleStatuses])

    useEffect(() => {
        officeControls?.setSelectedSeat(selectedSeatId)
    }, [officeControls, selectedSeatId])

    const selectedSeatStatus: OfficeSeatVisualStatus = selectedSeat?.roleId
        ? (roleStatuses.get(selectedSeat.roleId) ?? (selectedSeat.isRunning ? 'running' : 'idle'))
        : 'idle'

    const activeMobileTab: MobileNavTab = activeSection === 'schedules'
        ? 'schedules'
        : activeSection === 'models'
            ? 'models'
            : mobileView === 'dashboard'
                ? 'tasks'
                : 'office'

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
                    onRetrySeatSettings={() => {
                        setSeatSettingsError('')
                        setSeatSettingsRetry((retry) => retry + 1)
                    }}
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
                    onSelectTask={(taskId) => setOpenTask((current) => current && { ...current, taskId })}
                    onDismiss={() => setOpenTask(null)}
                />
            )}
        </div>
    )
}

export default App
