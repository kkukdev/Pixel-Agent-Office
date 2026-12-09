import type { RefObject } from 'react'

import type { DeveloperSeatStatus, OfficeControls } from '../engine/world/createOfficeLayout'
import { OFFICE_UPPER_CENTER_SEAT_ID, type OfficeSeatOption } from '../engine/world/officeSeat'
import type { AccountAuthStatus } from '../features/auth/GitHubAccount'
import { OnboardingCard } from '../features/auth/OnboardingCard'
import { OfficeCanvas } from '../features/office/OfficeCanvas'
import { ReviewTargetPicker } from '../features/reviews/ReviewTargetPicker'
import { TaskCommandForm } from '../features/tasks/TaskCommandForm'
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
  onSelectMobileView: (view: MobileView) => void
  seatOptions: OfficeSeatOption[]
  selectedSeatId: string | null
  selectedSeat: OfficeSeatOption | undefined
  onSeatSelect: (seatId: string | null) => void
  officeControls: OfficeControls | null
  onOfficeReady: (controls: OfficeControls) => void
  developerStatus: DeveloperSeatStatus
  developerWorkload: DeveloperWorkload | null
  taskListRevision: number
  onShowTask: (taskId: string, trigger: HTMLElement) => void
  onCommandRegistered: (taskId: string) => void
  onShowSeatCommand: () => void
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
  onSelectMobileView,
  seatOptions,
  selectedSeatId,
  selectedSeat,
  onSeatSelect,
  officeControls,
  onOfficeReady,
  developerStatus,
  developerWorkload,
  taskListRevision,
  onShowTask,
  onCommandRegistered,
  onShowSeatCommand,
  taskCommandHeadingRef,
  taskListHeadingRef,
}: WorkspaceViewProps) {
  const developerStatusText = developerStatus !== 'unknown' && developerWorkload
    ? `Developer · 실행 ${developerWorkload.running} · 대기 ${developerWorkload.queued}`
    : 'Developer 상태 미확인'

  return (
    <div hidden={hidden}>
      {isConnected && (
        <div className="workspace-view-switch" role="group" aria-label="모바일 화면">
          <button
            type="button"
            aria-controls="office-view"
            aria-pressed={mobileView === 'office'}
            onClick={() => onSelectMobileView('office')}
          >
            오피스
          </button>
          <button
            type="button"
            aria-controls="task-dashboard"
            aria-pressed={mobileView === 'dashboard'}
            onClick={() => onSelectMobileView('dashboard')}
          >
            작업 대시보드
          </button>
        </div>
      )}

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
            onSeatSelect={(seatId) => onSeatSelect(seatId)}
            onOfficeReady={onOfficeReady}
          />

          <div className="workspace-stage-footer">
            <span className="workspace-stage-hint">
              좌석 클릭으로 담당 에이전트 선택 · 휠/핀치로 확대 및 드래그 이동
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
                끝자리 이동 시연
              </Button>
              {isConnected && selectedSeat?.roleId && (
                <Button
                  className="workspace-mobile-shortcut"
                  variant="primary"
                  size="sm"
                  onClick={onShowSeatCommand}
                >
                  {selectedSeat.label}에 작업 지시
                </Button>
              )}
            </div>
          </div>
        </Panel>

        {isConnected ? (
          <div id="task-dashboard" className="workspace-dock">
            <Panel
              title="작업 지시"
              titleId="task-command-title"
              titleRef={taskCommandHeadingRef}
              titleTabIndex={-1}
              actions={
                <Button
                  className="workspace-mobile-shortcut"
                  variant="ghost"
                  size="sm"
                  onClick={() => taskListHeadingRef.current?.focus()}
                >
                  작업 목록
                </Button>
              }
            >
              <div className="workspace-seat-field">
                <label htmlFor="office-seat">좌석 선택</label>
                <select
                  id="office-seat"
                  value={selectedSeatId ?? ''}
                  disabled={seatOptions.length === 0}
                  onChange={(event) => onSeatSelect(event.target.value || null)}
                >
                  <option value="">좌석을 선택해 주세요</option>
                  {seatOptions.map(({ id, label }) => (
                    <option key={id} value={id}>{label}</option>
                  ))}
                </select>
              </div>
              <TaskCommandForm
                selectedSeat={selectedSeat}
                onCommandRegistered={onCommandRegistered}
              />
              <ReviewTargetPicker onReviewRegistered={onCommandRegistered} />
            </Panel>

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
    </div>
  )
}
