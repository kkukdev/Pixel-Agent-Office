import type { ReactNode } from 'react'

import './SectionView.css'


interface SectionViewProps {
    title: string
    description: string
    children: ReactNode
}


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
