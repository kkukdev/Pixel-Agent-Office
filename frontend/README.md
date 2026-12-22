# Pixel Agent Office 프런트엔드

Pixel Agent Office의 웹 앱입니다. React, TypeScript, Vite를 사용합니다.

## 로컬 실행

Node.js와 pnpm이 설치된 상태에서 저장소 루트에서 실행합니다.

```powershell
Set-Location frontend
pnpm install --frozen-lockfile
pnpm dev
```

터미널에 표시된 `Local` 주소를 브라우저에서 엽니다.

## 모델 설정 화면

[모델 설정 기능](src/features/settings/model/)에서 화면 조합, 공급자 키 카드, 역할별 모델 폼, 주·예비 모델 입력, 입력 검증과 관련 CSS를 관리합니다. [앱 셸](src/App.tsx)은 [모델 설정 진입점](src/features/settings/model/index.ts)에서 화면을 가져옵니다.

## 작업 지시와 목록

[작업 기능](src/features/tasks/)의 [작업 API](src/features/tasks/tasksApi.ts)가 역할 명령 등록(`/api/tasks/commands`), 작업 목록(`/api/tasks?limit=20`), 요약 카운트(`/api/tasks?limit=100`)와 PM 계획 조회 계약을 소유하며 [공통 HTTP 클라이언트](src/shared/api/apiClient.ts)를 재사용합니다. [워크스페이스 화면](src/app/WorkspaceView.tsx)은 [작업 기능 진입점](src/features/tasks/index.ts)에서 작업 지시 패널과 목록을 가져옵니다.

## 앱 조합과 기능 경계

[앱 조합 타입](src/app/appTypes.ts)이 섹션·모바일 탭·Developer 작업량 공통 타입을 소유해 `app/` 컴포넌트와 훅 간 역방향 참조를 방지합니다. [앱 셸](src/App.tsx)과 `src/app/`은 [인증](src/features/auth/index.ts), [오피스](src/features/office/index.ts), [작업](src/features/tasks/index.ts), [정기 리서치](src/features/research/index.ts), [모델 설정](src/features/settings/model/index.ts)의 공개 진입점만 참조합니다.

## 린트 및 빌드

`frontend/`에서 실행합니다.

```powershell
pnpm lint
pnpm build
```

프로젝트 소개와 개발 계획은 [루트 README](../README.md)를 참고하세요.
