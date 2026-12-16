import { useCallback, useRef, useState } from 'react'

import type { AppSection } from './AppHeader'
import type { MobileNavTab } from './MobileBottomNav'
import type { MobileView } from './WorkspaceView'


export type OpenTask = {
    taskId: string
    trigger: HTMLElement | null
}


/**
 * 상단 섹션, 모바일 하단 탭, 작업 상세 모달 및 포커스 이동 조율 훅
 *
 * @returns 내비게이션 상태, 섹션/모달 제어 핸들러 및 포커스 대상 ref
 */
export function useAppNavigation() {
    const [activeSection, setActiveSection] = useState<AppSection>('workspace')
    const [mobileView, setMobileView] = useState<MobileView>('office')
    const [openTask, setOpenTask] = useState<OpenTask | null>(null)
    const [taskListRevision, setTaskListRevision] = useState(0)
    const taskCommandHeadingRef = useRef<HTMLHeadingElement>(null)
    const taskListHeadingRef = useRef<HTMLHeadingElement>(null)

    const resetNavigationOnDisconnect = useCallback(() => {
        setActiveSection('workspace')
        setOpenTask(null)
    }, [])

    const showTask = useCallback((taskId: string, trigger: HTMLElement) => {
        setMobileView('dashboard')
        setOpenTask({ taskId, trigger })
    }, [])

    const showRegisteredTask = useCallback((taskId: string) => {
        const focused = document.activeElement
        const trigger = focused instanceof HTMLElement && focused !== document.body ? focused : null
        setTaskListRevision((revision) => revision + 1)
        setMobileView('dashboard')
        setOpenTask({ taskId, trigger })
    }, [])

    const handleMobileTabSelect = useCallback((tab: MobileNavTab) => {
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
    }, [])

    const showSeatCommand = useCallback(() => {
        setActiveSection('workspace')
        setMobileView('dashboard')
        window.requestAnimationFrame(() => taskCommandHeadingRef.current?.focus())
    }, [])

    const jumpToApprovals = useCallback(() => {
        setActiveSection('workspace')
        setMobileView('dashboard')
        window.requestAnimationFrame(() => taskListHeadingRef.current?.focus())
    }, [])

    const selectOpenTask = useCallback((taskId: string) => {
        setOpenTask((current) => current && { ...current, taskId })
    }, [])

    const dismissOpenTask = useCallback(() => {
        setOpenTask(null)
    }, [])

    const activeMobileTab: MobileNavTab = activeSection === 'schedules'
        ? 'schedules'
        : activeSection === 'models'
            ? 'models'
            : mobileView === 'dashboard'
                ? 'tasks'
                : 'office'

    return {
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
    }
}
