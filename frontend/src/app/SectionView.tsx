import type { ReactNode } from 'react'

import './SectionView.css'


interface SectionViewProps {
    title: string
    description: string
    children: ReactNode
}


/**
 * 정기 리서치·모델 설정 등 전체 폭 섹션 화면의 공통 제목 헤더와 본문 래퍼
 *
 * @param props 섹션 제목·설명 및 본문 자식 요소
 * @returns 섹션 뷰 컨테이너 JSX 요소
 */
export function SectionView({ title, description, children }: SectionViewProps) {
    return (
        <div className="section-view">
            <header className="section-view-header">
                <div>
                    <h2 className="section-view-title">{title}</h2>
                    <p className="section-view-description">{description}</p>
                </div>
            </header>
            {children}
        </div>
    )
}
