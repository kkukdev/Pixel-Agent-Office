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

## 린트 및 빌드

`frontend/`에서 실행합니다.

```powershell
pnpm lint
pnpm build
```

프로젝트 소개와 개발 계획은 [루트 README](../README.md)를 참고하세요.
