import './App.css'

import { useState, useCallback } from 'react'

import { GitHubAccount } from './features/auth/GitHubAccount'
import { OfficeCanvas } from './features/office/OfficeCanvas'
import { ReviewTargetPicker } from './features/reviews/ReviewTargetPicker'
import { TaskList } from './features/tasks/TaskList'

import type { OfficeControls } from './engine/world/createOfficeLayout'
import { useTaskEvents } from './shared/api/useTaskEvents'


function App() {
  const [selectedSeatId, setSelectedSeatId] = useState<string | null>(null)
  const [officeControls, setOfficeControls] = useState<OfficeControls | null>(null)
  const [isGitHubConnected, setIsGitHubConnected] = useState(false)
  const [lastRegisteredTaskId, setLastRegisteredTaskId] = useState<string | null>(null)

  const { connectionStatus, eventRevision } = useTaskEvents(isGitHubConnected)
  const seatOptions = officeControls?.seatOptions ?? []

  const handleGitHubConnectionChange = useCallback((connected: boolean) => {
      setIsGitHubConnected(connected)
      if (!connected) setLastRegisteredTaskId(null)
  }, [])

  return (
    <main className="pixel-agent-office">
      <header>
        <h1>Pixel Agent Office</h1>
        <GitHubAccount onConnectionChange={handleGitHubConnectionChange} />
      </header>

      <div className="office-layout">
        <section className="office-panel" aria-labelledby="office-title">
          <h2 id="office-title">오피스</h2>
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
            disabled={!officeControls?.playMovementDemo}
            onClick={() => officeControls?.playMovementDemo?.()}
          >
            끝자리 이동 시연
          </button>
          {isGitHubConnected && (
              <ReviewTargetPicker onReviewRegistered={setLastRegisteredTaskId} />
          )}
        </section>

        <section className="office-panel office-task-list" aria-labelledby="task-list-title">
            <h2 id="task-list-title">작업 목록</h2>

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
      </div>
    </main>
  )
}

export default App
