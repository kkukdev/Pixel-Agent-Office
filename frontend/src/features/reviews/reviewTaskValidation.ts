/**
 * PR 리뷰 게시 및 리뷰 상세 검증 호환 재노출 모듈
 * 공통 작업 상세 타입과 검증 구현은 `features/tasks/taskDetailValidation.ts`가 소유
 */

export {
    formatSearchStopReasonLabel,
    formatSearchTraceSummary,
    isValidReviewPublication,
    isValidTaskDetail as isValidReviewTask,
    isValidTaskSearchTrace,
    resolveReviewPublicationVisibility,
    resolveTaskHeading,
    type ReviewPublicationInfo,
    type ReviewPublicationMode,
    type SearchStopReason,
    type SearchTraceStatus,
    type TaskDetail as ReviewTask,
    type TaskFeedback,
    type TaskSearchRoundTrace,
    type TaskSearchTrace,
} from '../tasks/taskDetailValidation'
