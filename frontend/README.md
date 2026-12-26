# Pixel Agent Office 프런트엔드

Pixel Agent Office의 React·TypeScript 웹 앱입니다. 제품 소개와 백엔드 개발 환경은 [루트 README](../README.md)를 참고하세요.

## 로컬 실행

CI와 Docker 빌드에서 사용하는 Node.js 24와 pnpm 12 계열을 준비한 뒤, 사용자가 저장소 루트에서 아래 명령을 직접 실행합니다.

```powershell
Set-Location frontend
pnpm install --frozen-lockfile
pnpm run dev
```

로컬 GitHub 로그인은 브라우저에서 `http://localhost:5173`으로 접속합니다. `.env`의 `GITHUB_AUTH_REDIRECT_URI`와 GitHub App의 Callback URL은 `http://localhost:5173/api/auth/github/callback`으로 고정합니다. Vite가 다른 포트에서 시작했다면 `5173` 포트를 비운 뒤 개발 서버를 다시 실행합니다.

[Vite 설정](vite.config.ts)은 `/api` 요청을 `http://127.0.0.1:8000`으로 프록시합니다. 로그인과 실제 작업 처리를 확인하려면 [백엔드 API와 통합 워커](../README.md#2-백엔드-api-및-워커-실행-backend-디렉토리)를 함께 실행합니다.

## 모델 설정 화면

[모델 설정 기능](src/features/settings/model/)에서 화면 조합, 공급자 키 카드, 역할별 모델 폼, 주·예비 모델 입력, 입력 검증과 관련 CSS를 관리합니다. [앱 셸](src/App.tsx)은 [모델 설정 진입점](src/features/settings/model/index.ts)에서 화면을 가져옵니다.

## 작업 지시와 목록

[작업 기능](src/features/tasks/)의 [작업 API](src/features/tasks/tasksApi.ts)가 역할 명령 등록(`/api/tasks/commands`), 작업 목록(`/api/tasks?limit=20`), 요약 카운트(`/api/tasks?limit=100`)와 PM 계획 조회 계약을 소유하며 [공통 HTTP 클라이언트](src/shared/api/apiClient.ts)를 재사용합니다. [워크스페이스 화면](src/app/WorkspaceView.tsx)은 [작업 기능 진입점](src/features/tasks/index.ts)에서 작업 지시 패널과 목록을 가져옵니다.

## 앱 조합과 기능 경계

[앱 조합 타입](src/app/appTypes.ts)이 섹션·모바일 탭·Developer 작업량 공통 타입을 소유해 `app/` 컴포넌트와 훅 간 역방향 참조를 방지합니다. [앱 셸](src/App.tsx)과 `src/app/`은 [인증](src/features/auth/index.ts), [오피스](src/features/office/index.ts), [작업](src/features/tasks/index.ts), [정기 리서치](src/features/research/index.ts), [모델 설정](src/features/settings/model/index.ts)의 공개 진입점만 참조합니다.

## 테스트 및 빌드 검증

`frontend/`에서 실행합니다.

```powershell
node scripts/check-import-boundaries.mjs
pnpm run lint
node --test tests/apiClientLogging.test.mjs
pnpm run build
```

`pnpm run build`는 TypeScript 검사 후 Vite 빌드를 실행합니다. 수동 검증 시나리오와 실행 기록은 [UI/UX 검증 가이드](../docs/development/UI_UX_VERIFICATION.md), 관련 설계와 운영 가이드는 [문서 색인](../docs/README.md)을 참고하세요.
