import './App.css'

import { useState, useEffect, useCallback, useRef } from 'react'

import { AppHeader, type AppSection } from './app/AppHeader'
import { SystemStatusBanners } from './app/SystemStatusBanners'
import type { AccountAuthStatus } from './features/auth/GitHubAccount'
import { OnboardingCard } from './features/auth/OnboardingCard'
import { loadOfficeSeatAssignments } from './features/office/loadOfficeSeatAssignments'
import { OfficeCanvas } from './features/office/OfficeCanvas'
import { ResearchSchedules } from './features/research/ResearchSchedules'
import { ReviewTargetPicker } from './features/reviews/ReviewTargetPicker'
import { ModelSettings } from './features/settings/ModelSettings'
import { TaskCommandForm } from './features/tasks/TaskCommandForm'
import { TaskDetailDialog } from './features/tasks/TaskDetailDialog'
import { TaskList } from './features/tasks/TaskList'
import { useTaskSummaryCounts } from './features/tasks/useTaskSummaryCounts'

import type { OfficeControls, DeveloperSeatStatus } from './engine/world/createOfficeLayout'
import { OFFICE_UPPER_CENTER_SEAT_ID, type OfficeSeatOption } from './engine/world/officeSeat'
import { useTaskEvents } from './shared/api/useTaskEvents'


type DeveloperWorkload = {
  queued: number
  running: number
}

type OpenTask = { taskId: string; trigger: HTMLElement | null }
type MobileView = 'office' | 'dashboard'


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

  function selectMobileView(view: MobileView) {
    if (view === mobileView) return
    setMobileView(view)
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

  useEffect(() => {
    officeControls?.setDeveloperStatus(developerStatus)
  }, [officeControls, developerStatus])

  return (
    <div className="app-shell">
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

      <main className="pixel-agent-office">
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

        <div hidden={activeSection !== 'workspace'}>
          {isGitHubConnected && (
            <div className="office-view-switch" role="group" aria-label="모바일 화면">
              <button
                type="button"
                aria-controls="office-view"
                aria-pressed={mobileView === 'office'}
                onClick={() => selectMobileView('office')}
              >
                오피스
              </button>
              <button
                type="button"
                aria-controls="task-dashboard"
                aria-pressed={mobileView === 'dashboard'}
                onClick={() => selectMobileView('dashboard')}
              >
                작업 대시보드
              </button>
            </div>
          )}

          <div
            className="office-layout"
            data-mobile-view={isGitHubConnected ? mobileView : 'all'}
          >
            <section id="office-view" className="office-panel" aria-labelledby="office-title">
              <h2 id="office-title">
                {isGitHubConnected ? '오피스' : '오피스 미리보기'}
              </h2>

              {isGitHubConnected && (
                <p role="status">
                  {developerStatus !== 'unknown' && liveDeveloperWorkload
                    ? `Developer · 대기 ${liveDeveloperWorkload.queued}건 · 실행 ${liveDeveloperWorkload.running}건`
                    : 'Developer 상태 미확인'}
                </p>
              )}

              <OfficeCanvas onSeatSelect={setSelectedSeatId} onOfficeReady={setOfficeControls} />
              <div className="office-view-actions">
                <button
                  type="button"
                  disabled={
                    !officeControls?.playMovementDemo
                    || !seatOptions.some(({ id }) => id === OFFICE_UPPER_CENTER_SEAT_ID)
                  }
                  onClick={() => officeControls?.playMovementDemo?.()}
                >
                  끝자리 이동 시연
                </button>
                {isGitHubConnected && selectedSeat?.roleId && (
                  <button className="mobile-dashboard-shortcut" type="button" onClick={showSeatCommand}>
                    {selectedSeat.label}에 작업 지시
                  </button>
                )}
              </div>
            </section>

            {isGitHubConnected ? (
              <div id="task-dashboard" className="office-dashboard">
                <section className="office-panel" aria-labelledby="task-command-title">
                  <h2 id="task-command-title" tabIndex={-1} ref={taskCommandHeadingRef}>작업 지시</h2>
                  <button
                    className="mobile-dashboard-shortcut"
                    type="button"
                    onClick={() => taskListHeadingRef.current?.focus()}
                  >
                    작업 목록 바로가기
                  </button>
                  <label htmlFor="office-seat">좌석 선택</label>
                  <select
                    id="office-seat"
                    value={selectedSeatId ?? ''}
                    disabled={seatOptions.length === 0}
                    onChange={(event) => setSelectedSeatId(event.target.value || null)}
                  >
                    <option value="">좌석을 선택해 주세요</option>
                    {seatOptions.map(({ id, label }) => (
                      <option key={id} value={id}>{label}</option>
                    ))}
                  </select>
                  <TaskCommandForm selectedSeat={selectedSeat} onCommandRegistered={showRegisteredTask} />
                  <ReviewTargetPicker onReviewRegistered={showRegisteredTask} />
                </section>

                <section className="office-panel office-task-list" aria-labelledby="task-list-title">
                  <h2 id="task-list-title" tabIndex={-1} ref={taskListHeadingRef}>작업 목록</h2>
                  <TaskList
                    eventRevision={eventRevision + taskListRevision}
                    onOpenTask={showTask}
                  />
                </section>
              </div>
            ) : (
              <OnboardingCard authStatus={authStatus} onRetryCheck={handleAuthRetry} />
            )}
          </div>
        </div>

        {isGitHubConnected && activeSection === 'schedules' && (
          <ResearchSchedules
            eventRevision={eventRevision}
            onOpenTask={showTask}
          />
        )}

        {isGitHubConnected && activeSection === 'models' && <ModelSettings />}
      </main>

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
