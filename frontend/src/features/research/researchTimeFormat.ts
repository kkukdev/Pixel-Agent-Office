/**
 * 정기 리서치 시각 미리보기·UTC 오프셋·현지 시각 포맷 및 전달 상태 메타데이터 유틸리티
 */

import type { BadgeTone } from '../../shared/ui'
import type { DeliveryStatus } from './researchScheduleApi'


const RUN_TIME_FORMAT = new Intl.DateTimeFormat('ko-KR', {
    timeZone: 'UTC',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hourCycle: 'h23',
})

export const DELIVERY_STATUS_META: Record<DeliveryStatus, { label: string; tone: BadgeTone }> = {
    pending: { label: '전달 대기', tone: 'brand' },
    on_time: { label: '정시 완료', tone: 'success' },
    late: { label: '지연 완료', tone: 'warning' },
    overdue: { label: '목표 시각 지남', tone: 'danger' },
    undelivered: { label: '미전달', tone: 'danger' },
}


/**
 * 전달 목표 시각과 사전 시작 분을 기준으로 실제 시작 시각 미리보기 문자열 계산
 *
 * @param localTime `HH:MM` 형식의 목표 시각 문자열
 * @param leadMinutesRaw 사전 시작 분 입력 문자열
 * @returns 전날 여부를 포함한 시작 시각 문자열 또는 유효하지 않을 때 null
 */
export function computeLeadStartPreview(localTime: string, leadMinutesRaw: string): string | null {
    const match = /^(\d{2}):(\d{2})$/.exec(localTime)
    const lead = Number(leadMinutesRaw)
    if (!match || !Number.isInteger(lead) || lead < 1 || lead > 1439) return null
    const targetHours = Number(match[1])
    const targetMins = Number(match[2])
    if (targetHours > 23 || targetMins > 59) return null

    const targetMinutes = targetHours * 60 + targetMins
    const startRaw = targetMinutes - lead
    const isPreviousDay = startRaw < 0
    const normalized = ((startRaw % 1440) + 1440) % 1440
    const hours = String(Math.floor(normalized / 60)).padStart(2, '0')
    const minutes = String(normalized % 60).padStart(2, '0')

    return `${isPreviousDay ? '전날 ' : ''}${hours}:${minutes}`
}


/**
 * 분 단위 UTC 오프셋을 `UTC±HH:MM` 표기 문자열로 변환
 *
 * @param minutes UTC 대비 오프셋(분)
 * @returns 포맷된 UTC 오프셋 문자열
 */
export function formatUtcOffset(minutes: number): string {
    const absolute = Math.abs(minutes)
    const hours = String(Math.floor(absolute / 60)).padStart(2, '0')
    const remainder = String(absolute % 60).padStart(2, '0')
    return `UTC${minutes < 0 ? '-' : '+'}${hours}:${remainder}`
}


/**
 * UTC ISO 타임스탬프에 예약의 오프셋을 반영한 현지 시각 문자열 생성
 *
 * @param isoTimestamp UTC 기준 ISO 타임스탬프
 * @param utcOffsetMinutes 예약의 UTC 오프셋(분)
 * @returns `MM. DD. HH:MM:SS` 형식의 현지 시각 문자열
 */
export function formatScheduleLocalTime(isoTimestamp: string, utcOffsetMinutes: number): string {
    return RUN_TIME_FORMAT.format(new Date(Date.parse(isoTimestamp) + utcOffsetMinutes * 60_000))
}
