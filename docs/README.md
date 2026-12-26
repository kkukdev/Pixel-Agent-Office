# Pixel Agent Office 문서 색인

[프로젝트 소개와 로컬 시작](../README.md) · [프런트엔드 개발](../frontend/README.md)

## 현행 가이드와 기록

| 문서 | 내용 |
| --- | --- |
| [서버 배포](operations/DEPLOYMENT_GUIDE.md) | Docker Compose 4개 서비스, GitHub App과 Cloudflare 연결, 업데이트·롤백 |
| [백업 및 복구](operations/BACKUP_AND_RECOVERY.md) | SQLite·설정·시크릿 백업, 별도 디렉터리 시험 복원, 운영 복원 |
| [DB 마이그레이션 안내](../backend/migrations/README) | Alembic 설정, 리비전 위치와 운영 절차 |
| [UI/UX 아키텍처](architecture/UI_UX_ARCHITECTURE.md) | 화면 구조, 데스크톱·모바일 배치, 역할 지정 및 작업 흐름 |
| [디자인 시스템](architecture/DESIGN_SYSTEM.md) | 색상·서체 토큰, 공용 컴포넌트, 픽셀 에셋 배치와 라이선스 |
| [UI/UX 검증](development/UI_UX_VERIFICATION.md) | 현행 로컬·CI·브라우저 검증 방법과 이전 실행 기록 |
| [ADR 0001](adr/0001-module-boundaries-and-compatibility.md) | 모듈 소유권, 공개 진입점, CLI 호환 및 회귀 검증 기준 |
| [문서 이동 및 소유권 변경표](development/REFACTORING_PLAN.md#101-문서-이동-및-소유권-변경표) | 이전·현재 경로, 문서별 소유 내용과 보존 근거 |
| [R6 검증 근거](development/REFACTORING_PLAN.md#104-r6-검증-근거-및-인수-대기-항목) | D01~D08 확인 자료와 R7 검증·R8 인수 대기 항목 |
| [커밋 메시지 규칙](development/COMMIT_CONVENTION.md) | 커밋 제목·본문·푸터 작성 기준과 예시 |
| [개발 에이전트 지침](../AGENTS.md) | 변경 범위, 사용자 설치·Git 권한, 주석과 검증 기준 |

## 개발 계획

| 문서 | 적용 범위 |
| --- | --- |
| [리팩터링 계획](development/REFACTORING_PLAN.md) | R0~R8의 모듈 정비, 문서 이동, 회귀 검증과 인수 기준 |
| [멀티 런타임 아키텍처](architecture/MULTI_RUNTIME_ARCHITECTURE.md) | 읽기 전용 Runner PoC와 Codex·Antigravity 선택, Preview Manager 확장 설계 |
| [Agent Server PoC 실행 및 검증](../agent-server/README.md) | 독립 테스트 서비스, 내부 인증, 샘플 읽기 및 컨테이너 격리 점검 |

멀티 런타임 확장은 R0~R8 완료 및 사용자 승인 이후 착수합니다. 현재 작업은 통합 워커와 API 기반 LLM 공급자 연동으로 실행됩니다.
