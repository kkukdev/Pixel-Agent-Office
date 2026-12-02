import './App.css'

import { useState, useEffect, useCallback } from 'react'

import { GitHubAccount } from './features/auth/GitHubAccount'
import { loadOfficeSeatAssignments } from './features/office/loadOfficeSeatAssignments'
import { OfficeCanvas } from './features/office/OfficeCanvas'
import { ResearchSchedules } from './features/research/ResearchSchedules'
import { ReviewTargetPicker } from './features/reviews/ReviewTargetPicker'
import { TaskCommandForm } from './features/tasks/TaskCommandForm'
import { TaskList } from './features/tasks/TaskList'

import type { OfficeControls, DeveloperSeatStatus } from './engine/world/createOfficeLayout'
import { OFFICE_UPPER_CENTER_SEAT_ID, type OfficeSeatOption } from './engine/world/officeSeat'
import { useTaskEvents } from './shared/api/useTaskEvents'


type DeveloperWorkload = {
    queued: number
    running: number
}


function App() {
  const [selectedSeatId, setSelectedSeatId] = useState<string | null>(null)
  const [officeControls, setOfficeControls] = useState<OfficeControls | null>(null)
  const [configuredSeats, setConfiguredSeats] = useState<OfficeSeatOption[] | null>(null)
  const [seatSettingsError, setSeatSettingsError] = useState('')
  const [seatSettingsRetry, setSeatSettingsRetry] = useState(0)
  const [isGitHubConnected, setIsGitHubConnected] = useState(false)
  const [lastRegisteredTaskId, setLastRegisteredTaskId] = useState<string | null>(null)
  const [developerWorkload, setDeveloperWorkload] = useState<DeveloperWorkload | null>(null)

  const { connectionStatus, eventRevision } = useTaskEvents(isGitHubConnected)
  const seatOptions = configuredSeats ?? officeControls?.seatOptions ?? []
  const selectedSeat = seatOptions.find(({ id }) => id === selectedSeatId)

  const handleGitHubConnectionChange = useCallback((connected: boolean) => {
      setIsGitHubConnected(connected)
      if (!connected) {
          setLastRegisteredTaskId(null)
          setConfiguredSeats(null)
          setSeatSettingsError('')
      }
  }, [])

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
          setDeveloperWorkload(null)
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

  let developerStatus: DeveloperSeatStatus = 'unknown'

  if (isGitHubConnected && connectionStatus === 'connected' && developerWorkload) {
      if (developerWorkload.running > 0) developerStatus = 'running'
      else if (developerWorkload.queued > 0) developerStatus = 'queued'
      else developerStatus = 'idle'
  }

  useEffect(() => {
      officeControls?.setDeveloperStatus(developerStatus)
  }, [officeControls, developerStatus])

  return (
    <main className="pixel-agent-office">
      <header>
        <h1>Pixel Agent Office</h1>
        <GitHubAccount onConnectionChange={handleGitHubConnectionChange} />
      </header>

      <div className="office-layout">
        <section className="office-panel" aria-labelledby="office-title">
          <h2 id="office-title">오피스</h2>

          {isGitHubConnected && (
            <p role="status">
              {developerStatus !== 'unknown' && developerWorkload
                ? `Developer · 대기 ${developerWorkload.queued}건 · 실행 ${developerWorkload.running}건`
                : 'Developer 상태 미확인'}
            </p>
          )}

          {isGitHubConnected && seatSettingsError && (
            <>
              <p role="alert">{seatSettingsError} 현재 배치를 유지합니다.</p>
              <button
                type="button"
                onClick={() => {
                  setSeatSettingsError('')
                  setSeatSettingsRetry((retry) => retry + 1)
                }}
              >
                좌석 설정 다시 불러오기
              </button>
            </>
          )}

          <OfficeCanvas onSeatSelect={setSelectedSeatId} onOfficeReady={setOfficeControls} />
        </section>

        <section className="office-panel" aria-labelledby="task-command-title">
          <h2 id="task-command-title">작업 지시</h2>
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
          {isGitHubConnected && (
            <>
              <TaskCommandForm selectedSeat={selectedSeat} onCommandRegistered={setLastRegisteredTaskId} />
              <ReviewTargetPicker onReviewRegistered={setLastRegisteredTaskId} />
            </>
          )}
        </section>

        <section className="office-panel office-task-list" aria-labelledby="task-list-title">
            <h2 id="task-list-title" tabIndex={-1}>작업 목록</h2>

            {isGitHubConnected && connectionStatus === 'reconnecting' && (
                <p role="status">실시간 연결을 다시 시도하는 중입니다.</p>
            )}
            {isGitHubConnected && connectionStatus === 'disconnected' && (
                <p role="status">실시간 연결이 끊겼습니다. 로그인 상태를 확인해 주세요.</p>
            )}

            {isGitHubConnected ? (
                <TaskList
                    key={lastRegisteredTaskId ?? 'task-list'}
                    initialTaskId={lastRegisteredTaskId}
                    eventRevision={eventRevision}
                />
            ) : (
                <p>작업 목록을 보려면 GitHub 계정을 연결해 주세요.</p>
            )}
        </section>

        {isGitHubConnected && (
          <ResearchSchedules
            eventRevision={eventRevision}
            onOpenTask={(taskId) => {
              setLastRegisteredTaskId(taskId)
              document.getElementById('task-list-title')?.focus()
            }}
          />
        )}
      </div>
    </main>
  )
}

export default App
