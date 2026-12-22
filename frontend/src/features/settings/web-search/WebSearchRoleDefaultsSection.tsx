import { Badge } from '../../../shared/ui'
import {
    SEARCH_MODE_OPTIONS,
    type RoleSearchPolicy,
    type WebSearchMode,
} from './webSearchValidation'


export interface WebSearchRoleDefaultsSectionProps {
    roles: readonly RoleSearchPolicy[]
    roleDefaults: Record<string, WebSearchMode>
    error?: string
    onChangeRoleDefault: (roleId: string, mode: WebSearchMode) => void
}


/**
 * 에이전트 역할별 기본 웹 검색 모드(항상·자동·끄기) 선택 섹션
 *
 * @param props 역할 목록, 선택된 역할별 기본 모드, 오류 메시지 및 변경 콜백
 * @returns 역할별 기본 웹 검색 모드 섹션 JSX 요소
 */
export function WebSearchRoleDefaultsSection({
    roles,
    roleDefaults,
    error,
    onChangeRoleDefault,
}: WebSearchRoleDefaultsSectionProps) {
    return (
        <section className="web-search-policy-section" aria-label="역할별 기본 웹 검색 모드">
            <header className="web-search-section-header">
                <div className="web-search-section-heading">
                    <h4 className="web-search-section-title">역할별 기본 웹 검색 모드</h4>
                    <p className="settings-field-hint">
                        항상: 매 작업 시 웹 검색 수행 · 자동: 최신 정보가 필요하다고 판단될 때만 검색 · 끄기: 웹 검색 생략
                    </p>
                </div>
            </header>

            <div className="web-search-roles-grid">
                {roles.map((role) => {
                    const currentMode = roleDefaults[role.role_id] ?? role.default_mode
                    return (
                        <div key={role.role_id} className="web-search-role-row">
                            <Badge roleId={role.role_id}>{role.label}</Badge>
                            <div
                                className="model-max-tokens-presets"
                                role="group"
                                aria-label={`${role.label} 기본 웹 검색 모드`}
                            >
                                {SEARCH_MODE_OPTIONS.map((option) => (
                                    <button
                                        key={option.value}
                                        type="button"
                                        className="model-preset-chip"
                                        aria-pressed={currentMode === option.value}
                                        onClick={() => onChangeRoleDefault(role.role_id, option.value)}
                                    >
                                        {option.label}
                                    </button>
                                ))}
                            </div>
                        </div>
                    )
                })}
            </div>

            {error && (
                <p className="settings-field-error" role="alert">{error}</p>
            )}
        </section>
    )
}
