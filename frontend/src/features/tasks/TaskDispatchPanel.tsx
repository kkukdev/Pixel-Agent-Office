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
                        <SelectedAgentCard selectedSeat={selectedSeat} />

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
