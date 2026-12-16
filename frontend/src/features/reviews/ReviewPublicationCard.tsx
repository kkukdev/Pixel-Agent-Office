import { useState } from 'react'

import { ApiError, getErrorMessage, requestJson } from '../../shared/api/apiClient'
import { classifyClientError, logClientEvent } from '../../shared/log/clientLog'
import { AlertBanner, Badge, Button, ConfirmDialog } from '../../shared/ui'
import {
    isValidReviewPublication,
    type ReviewPublicationInfo,
    type ReviewPublicationMode,
    type TaskFeedback,
} from './reviewTaskValidation'


const PUBLICATION_MODE_LABELS: Record<ReviewPublicationMode, string> = {
    internal: '오피스 내부',
    github: 'GitHub PR',
    both: '오피스 내부 및 GitHub PR',
}

const PUBLICATION_ERRORS: Record<string, string> = {
    github_publish_permission_denied: '작업 또는 GitHub App에 리뷰 게시 권한이 없습니다.',
    github_publish_visibility: '비공개 저장소로 확인할 수 없어 GitHub 게시를 중단했습니다.',
    github_publish_pr_changed: '리뷰 이후 PR이 닫혔거나 커밋이 변경되었습니다.',
    github_publish_unconfirmed: 'GitHub에서 게시 결과를 확인하지 못했습니다. PR에서 게시 여부를 확인해 주세요.',
    github_publish_failed: 'GitHub에 리뷰를 게시하지 못했습니다.',
}


export interface ReviewPublicationCardProps {
    taskId: string
    publication: ReviewPublicationInfo | null
    canManualPublish: boolean
    onPublished: (publication: ReviewPublicationInfo) => void
    onNeedRefresh: () => void
}


/**
 * PR 리뷰 게시 위치 요약 및 완료된 내부 리뷰의 GitHub PR 수동 게시 카드
 *
 * @param props 작업 ID, 현재 게시 상태, 수동 게시 가능 여부 및 완료/새로고침 콜백
 * @returns 리뷰 게시 카드와 확인 다이얼로그 JSX 요소
 */
export function ReviewPublicationCard({
    taskId,
    publication,
    canManualPublish,
    onPublished,
    onNeedRefresh,
}: ReviewPublicationCardProps) {
    const [confirmPublishOpen, setConfirmPublishOpen] = useState(false)
    const [isPublishingReview, setIsPublishingReview] = useState(false)
    const [publishFeedback, setPublishFeedback] = useState<TaskFeedback | null>(null)

    async function publishReviewToGitHub() {
        if (isPublishingReview) return

        setIsPublishingReview(true)
        setPublishFeedback(null)
        try {
            const published = await requestJson<unknown>(
                `/api/tasks/${encodeURIComponent(taskId)}/review-publication`,
                {
                    method: 'POST',
                    action: 'task-review-publish',
                    fallbackMessage: 'GitHub PR에 리뷰를 게시하지 못했습니다.',
                    statusMessages: {
                        401: 'GitHub 계정을 다시 연결해 주세요.',
                    },
                },
            )
            if (!isValidReviewPublication(published)) {
                throw new Error('리뷰 게시 응답 형식이 올바르지 않습니다.')
            }

            setConfirmPublishOpen(false)
            logClientEvent('review_manual_publish_succeeded', {
                area: 'reviews',
                action: 'task-review-publish',
                taskId,
                status: published.mode,
            })
            onPublished(published)
            setPublishFeedback({ status: 'saved', message: 'GitHub PR에 리뷰 보고서를 게시했습니다.' })
        } catch (error) {
            logClientEvent(
                'review_manual_publish_failed',
                {
                    area: 'reviews',
                    action: 'task-review-publish',
                    taskId,
                    status: error instanceof ApiError ? error.status : undefined,
                    errorCode: classifyClientError(error),
                },
                'warn',
            )
            if (error instanceof ApiError && (error.status === 409 || error.status === 502)) {
                onNeedRefresh()
            }
            setConfirmPublishOpen(false)
            setPublishFeedback({
                status: 'error',
                message: getErrorMessage(error, 'GitHub PR에 리뷰를 게시하지 못했습니다.'),
            })
        } finally {
            setIsPublishingReview(false)
        }
    }

    return (
        <>
            <section aria-label="리뷰 게시 결과" className="task-publication-card">
                <div className="task-publication-header">
                    <div className="task-publication-badges">
                        <p className="task-detail-section-label">리뷰 게시 위치</p>
                        {publication && (
                            <Badge tone="brand">
                                {PUBLICATION_MODE_LABELS[publication.mode]}
                            </Badge>
                        )}
                        {publication?.error_code ? (
                            <Badge tone="warning" dot>게시 주의</Badge>
                        ) : publication?.github_url ? (
                            <Badge tone="success" dot>GitHub 게시됨</Badge>
                        ) : (
                            <Badge tone="neutral">내부 저장</Badge>
                        )}
                    </div>

                    <div className="task-publication-actions">
                        {canManualPublish && (
                            <Button
                                variant="primary"
                                size="sm"
                                disabled={isPublishingReview}
                                isLoading={isPublishingReview}
                                onClick={() => setConfirmPublishOpen(true)}
                            >
                                {isPublishingReview ? 'GitHub 게시 중…' : 'GitHub PR에 게시'}
                            </Button>
                        )}
                        {publication?.github_url && (
                            <a
                                className="task-publication-link"
                                href={publication.github_url}
                                target="_blank"
                                rel="noopener noreferrer"
                            >
                                GitHub에서 리뷰 열기 ↗
                            </a>
                        )}
                    </div>
                </div>

                {publishFeedback && (
                    <AlertBanner
                        tone={publishFeedback.status === 'error' ? 'danger' : 'success'}
                        compact
                    >
                        {publishFeedback.message}
                    </AlertBanner>
                )}

                {publication?.error_code && (
                    <AlertBanner tone="warning" compact>
                        {publication.mode === 'both' && '오피스 보고서를 저장했습니다. '}
                        {PUBLICATION_ERRORS[publication.error_code] ?? publication.error_code}
                    </AlertBanner>
                )}
            </section>

            <ConfirmDialog
                open={confirmPublishOpen}
                title="GitHub PR에 리뷰 보고서 게시"
                description="아래 오피스 내부 PR 리뷰 보고서를 해당 GitHub PR 댓글로 게시합니다. 공개 저장소인 경우 외부에서 열람할 수 있으므로 민감한 정보가 없는지 확인한 뒤 게시해 주세요. (@ 멘션과 이미지·HTML 태그는 자동으로 무력화됩니다.)"
                confirmLabel="GitHub PR에 게시"
                cancelLabel="취소"
                confirmVariant="primary"
                isPending={isPublishingReview}
                onConfirm={() => { void publishReviewToGitHub() }}
                onCancel={() => setConfirmPublishOpen(false)}
            />
        </>
    )
}
