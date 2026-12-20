import type { RefObject } from 'react'

import type { OfficeSeatOption } from '../../engine/world/officeSeat'
import { Button, Panel, Tabs, type TabOption } from '../../shared/ui'
import { ReviewTargetPicker } from '../reviews/ReviewTargetPicker'
import { SelectedAgentCard } from './SelectedAgentCard'
import { TaskCommandForm } from './TaskCommandForm'
import './TaskDispatchPanel.css'


export type DispatchTab = 'command' | 'review'

const dispatchTabOptions: readonly TabOption<DispatchTab>[] = [
    { value: 'command', label: '에이전트 명령', controlsId: 'dispatch-pane-command' },
    { value: 'review', label: 'GitHub PR 리뷰', controlsId: 'dispatch-pane-review' },
]

interface TaskDispatchPanelProps {
    activeTab: DispatchTab
    onTabChange: (tab: DispatchTab) => void
    seatOptions: OfficeSeatOption[]
    selectedSeatId: string | null
    selectedSeat: OfficeSeatOption | undefined
    onSeatSelect: (seatId: string | null) => void
    onTaskRegistered: (taskId: string) => void
    headingRef: RefObject<HTMLHeadingElement | null>
    onJumpToTaskList: () => void
}


interface RoleDispatchOption {
    roleId: string
    roleLabel: string
    totalSeats: number
    runningSeats: number
    representativeSeatId: string
}


/**
 * 15개 개별 좌석 목록을 명령 대상 역할 단위로 묶고 대표 좌석(유휴 좌석 우선)을 계산
 *
 * @param seatOptions 오피스 전체 좌석 옵션 목록
 * @returns 중복 없는 역할별 선택 옵션 목록
 */
function buildRoleDispatchOptions(seatOptions: OfficeSeatOption[]): RoleDispatchOption[] {
    const groups = new Map<string, RoleDispatchOption>()
    for (const seat of seatOptions) {
        if (!seat.roleId) continue
        const existing = groups.get(seat.roleId)
        if (!existing) {
            groups.set(seat.roleId, {
                roleId: seat.roleId,
                roleLabel: seat.roleLabel ?? seat.roleId,
                totalSeats: 1,
                runningSeats: seat.isRunning ? 1 : 0,
                representativeSeatId: seat.id,
            })
            continue
        }
        existing.totalSeats += 1
        if (seat.isRunning) {
            existing.runningSeats += 1
        }
        // 기존 대표 좌석이 실행 중이고 새 좌석이 대기 중이면 유휴 좌석으로 대표 교체
        const currentRep = seatOptions.find((candidate) => candidate.id === existing.representativeSeatId)
        if (currentRep?.isRunning && !seat.isRunning) {
            existing.representativeSeatId = seat.id
        }
    }
    return Array.from(groups.values())
}


/**
 * 에이전트 명령 지시 탭과 GitHub PR 수동 리뷰 요청 탭을 전환하는 우측 작업 지시 도크 패널
 *
 * @param props 활성 탭, 좌석 목록/선택 상태, 등록 완료 콜백 및 제목 포커스 ref
 * @returns 작업 지시 패널 JSX 요소
 */
export function TaskDispatchPanel({
    activeTab,
    onTabChange,
    seatOptions,
    selectedSeatId,
    selectedSeat,
    onSeatSelect,
    onTaskRegistered,
    headingRef,
    onJumpToTaskList,
}: TaskDispatchPanelProps) {
    const activeSeat = selectedSeat ?? seatOptions.find((seat) => seat.id === selectedSeatId)
    const roleOptions = buildRoleDispatchOptions(seatOptions)
    const selectedRoleId = activeSeat?.roleId ?? ''
    const selectedRoleOption = roleOptions.find((option) => option.roleId === selectedRoleId)

    return (
        <Panel
            title="작업 지시"
            titleId="task-command-title"
            titleRef={headingRef}
            titleTabIndex={-1}
            actions={
                <Button
                    className="workspace-mobile-shortcut"
                    variant="ghost"
                    size="sm"
                    onClick={onJumpToTaskList}
                >
                    작업 목록
                </Button>
            }
        >
            <div className="task-dispatch-body">
                <Tabs
                    variant="segmented"
                    ariaLabel="작업 지시 유형"
                    options={dispatchTabOptions}
                    value={activeTab}
                    onChange={onTabChange}
                />

                {activeTab === 'command' ? (
                    <div id="dispatch-pane-command" className="task-dispatch-pane" role="tabpanel">
                        <SelectedAgentCard
                            selectedSeat={activeSeat}
                            roleStats={selectedRoleOption ? {
                                totalSeats: selectedRoleOption.totalSeats,
                                runningSeats: selectedRoleOption.runningSeats,
                            } : undefined}
                        />

                        <div className="workspace-seat-field">
                            <label htmlFor="office-role">담당 역할</label>
                            <select
                                id="office-role"
                                value={selectedRoleId}
                                disabled={roleOptions.length === 0}
                                onChange={(event) => {
                                    const nextRoleId = event.target.value
                                    if (!nextRoleId) {
                                        onSeatSelect(null)
                                        return
                                    }
                                    const targetRole = roleOptions.find((option) => option.roleId === nextRoleId)
                                    onSeatSelect(targetRole?.representativeSeatId ?? null)
                                }}
                            >
                                <option value="">역할을 선택해 주세요</option>
                                {roleOptions.map(({ roleId, roleLabel, totalSeats, runningSeats }) => (
                                    <option key={roleId} value={roleId}>
                                        {runningSeats > 0
                                            ? `${roleLabel} (${runningSeats}/${totalSeats} 실행 중)`
                                            : `${roleLabel} (${totalSeats}석)`}
                                    </option>
                                ))}
                            </select>
                        </div>

                        <TaskCommandForm
                            selectedSeat={activeSeat}
                            onCommandRegistered={onTaskRegistered}
                        />
                    </div>
                ) : (
                    <div id="dispatch-pane-review" className="task-dispatch-pane" role="tabpanel">
                        <p className="task-dispatch-review-intro">
                            GitHub App 설치 범위와 서버 허용 목록에 등록된 저장소의 열린 PR을 Developer에게 수동 리뷰 요청합니다.
                        </p>
                        <ReviewTargetPicker onReviewRegistered={onTaskRegistered} />
                    </div>
                )}
            </div>
        </Panel>
    )
}
