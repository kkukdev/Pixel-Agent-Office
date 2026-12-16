import { AlertBanner, Badge, Button, EmptyState, Panel } from '../../shared/ui'
import type { AccountAuthStatus } from './GitHubAccount'
import './OnboardingCard.css'


interface OnboardingCardProps {
    authStatus: AccountAuthStatus
    onRetryCheck: () => void
}


/**
 * 미로그인·세션 확인 중·조회 실패 상태에 맞춰 관리자 연결 안내와 로그인 진입 링크를 표시하는 카드
 *
 * @param props 현재 인증 상태 및 세션 재확인 콜백
 * @returns 온보딩 안내 패널 JSX 요소
 */
export function OnboardingCard({ authStatus, onRetryCheck }: OnboardingCardProps) {
    if (authStatus === 'loading') {
        return (
            <Panel title="관리자 인증 확인" titleId="onboarding-title">
                <EmptyState
                    loading
                    title="GitHub 관리자 세션을 확인하고 있습니다"
                    description="세션이 확인되면 15석 좌석 배치와 실시간 작업 대시보드가 자동으로 열립니다."
                />
            </Panel>
        )
    }

    if (authStatus === 'error') {
        return (
            <Panel title="연결 상태를 확인할 수 없습니다" titleId="onboarding-title">
                <div className="onboarding-card">
                    <AlertBanner
                        tone="danger"
                        title="GitHub 세션 조회에 실패했습니다"
                        action={
                            <Button variant="secondary" size="sm" onClick={onRetryCheck}>
                                다시 확인
                            </Button>
                        }
                    >
                        API 서버 응답이나 네트워크 상태를 확인한 뒤 다시 시도해 주세요.
                    </AlertBanner>
                    <a className="onboarding-card-cta" href="/api/auth/github/login">
                        GitHub 관리자 로그인 페이지로 이동
                    </a>
                </div>
            </Panel>
        )
    }

    return (
        <Panel
            variant="accent"
            title="관리자 계정 연결"
            titleId="onboarding-title"
            subtitle="단일 관리자 셀프호스팅 오피스"
        >
            <div className="onboarding-card">
                <div className="onboarding-card-badge-row">
                    <Badge tone="brand">15석 실시간 오피스</Badge>
                    <Badge tone="creative">저장소 격리</Badge>
                    <Badge tone="neutral">A/B/C 작업 권한</Badge>
                </div>

                <p className="onboarding-card-lead">
                    서버에 등록된 관리자 GitHub 계정으로 로그인하면 좌석별 에이전트 명령, 연결된 저장소 PR 리뷰, 정기 리서치, 모델 설정을 사용할 수 있습니다.
                </p>

                <ul className="onboarding-card-list">
                    <li className="onboarding-card-item">
                        <strong>직접 역할 지시 및 PM 자동 계획</strong>
                        <span>오피스 좌석에서 담당 에이전트를 선택해 작업을 배정하고 실시간 상태를 추적합니다.</span>
                    </li>
                    <li className="onboarding-card-item">
                        <strong>허용 저장소 한정 PR 리뷰</strong>
                        <span>GitHub App 설치 범위와 서버 허용 목록에 등록된 저장소의 PR만 안전하게 리뷰·게시합니다.</span>
                    </li>
                    <li className="onboarding-card-item">
                        <strong>작업별 승인 경계와 상태 복구</strong>
                        <span>추가 권한이나 요구사항 변경이 필요하면 실행 슬롯을 비우고 관리자 승인을 기다립니다.</span>
                    </li>
                </ul>

                <a className="onboarding-card-cta" href="/api/auth/github/login">
                    GitHub 관리자 계정으로 연결
                </a>

                <p className="onboarding-card-footnote">
                    미등록 GitHub 계정이나 유효하지 않은 인증 요청은 서버에서 자동으로 거부됩니다.
                </p>
            </div>
        </Panel>
    )
}
