<h1 align="center">Pixel Agent Office</h1>

<p align="center">
  <strong>AI 에이전트에게 일을 맡기고, 15석 픽셀 오피스에서 실시간으로 협업·승인·리뷰하세요.</strong>
</p>

<p align="center">
  <img alt="Python 3.13" src="https://img.shields.io/badge/Python-3.13-3776AB?style=flat-square&logo=python&logoColor=white" />
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white" />
  <img alt="React 19" src="https://img.shields.io/badge/React-19-20232A?style=flat-square&logo=react&logoColor=61DAFB" />
  <img alt="TypeScript" src="https://img.shields.io/badge/TypeScript-3178C6?style=flat-square&logo=typescript&logoColor=white" />
  <img alt="PixiJS 8" src="https://img.shields.io/badge/PixiJS-8-E72264?style=flat-square" />
  <img alt="SQLite WAL" src="https://img.shields.io/badge/SQLite-WAL-003B57?style=flat-square&logo=sqlite&logoColor=white" />
  <img alt="Docker Compose" src="https://img.shields.io/badge/Docker_Compose-2496ED?style=flat-square&logo=docker&logoColor=white" />
</p>

<p align="center">
  <a href="#주요-기능">주요 기능</a> ·
  <a href="#오피스-역할-및-15석-배치">15석 배치</a> ·
  <a href="#시스템-아키텍처">아키텍처</a> ·
  <a href="#빠른-시작-로컬-개발">로컬 실행</a> ·
  <a href="#서버-배포">서버 배포</a> ·
  <a href="#문서">문서</a>
</p>

---

**Pixel Agent Office**는 개인 Linux 서버에 직접 배포해 사용하는 **단일 관리자용 셀프호스팅 AI 업무 플랫폼**입니다.  
6개 전문 역할(15석)의 에이전트가 배치된 2D 픽셀 오피스에서 직접 명령·PM 자동 계획·GitHub PR 리뷰·정기 리서치를 실행하고, PC와 모바일 브라우저에서 실시간 진행 상황과 승인 요청을 제어할 수 있습니다.

## 주요 기능

- **실시간 15석 픽셀 오피스**
    - PixiJS 8 기반 576×448(36×28 타일) 컴팩트 오피스 맵(대표실·프로젝트실·중앙 업무 공간·회의실·탕비실·쇼룸)과 12종 캐릭터 스프라이트를 제공합니다.
    - 실행 중 타이핑/독서 애니메이션, PC 모니터 점등, 머리 위 상태 말풍선(실행 중·승인 대기·실패), 좌석 호버 툴팁, 줌/팬 뷰포트 HUD, 대표실 왕복 A\* 이동 시연을 지원합니다.
- **역할 지정 명령 및 PM 자동 계획(Orchestration)**
    - 작업 지시 패널에서 담당 역할을 선택하거나 오피스 좌석을 클릭해 역할을 지정할 수 있습니다.
    - PM(`pm`)에게 복합 목표를 맡기면 선행 의존성이 있는 단계(DAG)로 나눕니다. 의존성과 실행 한도를 만족하는 단계는 병렬 실행하며, 모든 단계 완료 후 통합 보고서를 생성합니다.
- **GitHub PR 리뷰 및 안전한 게시**
    - `config/repos.yaml` 허용 목록과 GitHub App 설치 범위를 교차 검증해 허가된 저장소의 PR만 리뷰합니다.
    - 웹 UI에서 열린 PR을 직접 선택하거나 GitHub 웹훅(HMAC-SHA256 서명 검증·중복 방지)으로 자동 리뷰를 접수할 수 있습니다.
    - 오피스 내부 저장 및 GitHub PR 댓글 게시(수동 공개 게시, `@` 멘션·HTML 무력화, 커밋 변경 감지, 멱등성 복구)를 지원합니다.
- **정기 리서치 예약 및 재시도 타임라인**
    - `지정 시각 시작` 또는 `전달 목표 시각 + 사전 시작(분)` 방식으로 매일 반복되는 기술·보안 리서치를 예약합니다.
    - 누락 복구 유예 시간과 지수 백오프 자동 재시도(최대 5회), 회차별 전달 상태(`정시 완료`·`지연 완료`·`목표 시각 지남`·`미전달`)와 시도 타임라인을 추적합니다.
- **멀티 LLM 공급자, 웹 검색 및 동시 실행 한도 제어**
    - **NVIDIA Build**, **OpenAI**, **Google Gemini**, **EXAONE** 4종 공급자를 지원하며, 하위 탭으로 정리된 관리자 설정 화면에서 API 키 검증·저장, 모델 카탈로그 조회, 단문 응답 테스트를 수행합니다.
    - **Tavily · Brave Search API** 기반 공용 웹 검색은 자료가 부족하면 설정된 회전·쿼리·시간 예산 안에서 재검색합니다. 검증된 링크가 있으면 답변에 `## 참고 출처`를 첨부하고, 검색 회전 기록이 저장된 작업은 상세 화면에서 회전별 결과와 중단 이유를 확인할 수 있습니다. [웹 검색 설정 예제](config/search.example.yaml)
    - 역할별 주 모델·예비 모델(자동 폴백)·`max_tokens`와 오피스 전역(`max_concurrent_tasks`)·모델별·역할별(0~배정 좌석 수) 동시 실행 한도를 워커 재시작 없이 실시간 반영합니다.
- **권한 경계(A/B/C), 장애 복구 및 구조화 운영 로그**
    - 작업별 권한 모드 `A(승인형)` · `B(반자율형, 기본)` · `C(자율형)`을 지원하며, 임시 도구 권한 요청과 요구사항 변경안(승인·거절 후 대안 탐색/PM 재계획/중단)을 웹에서 결정할 수 있습니다.
    - SQLite WAL 모드와 실행 임대(lease) 만료 자동 복구, API 키·토큰·본문·예외 원문을 배제한 JSON 구조화 운영 로그를 제공합니다.

## 오피스 역할 및 15석 배치

기본 배치는 [`config/agents.example.yaml`](config/agents.example.yaml)에 정의되어 있으며, `config/agents.yaml`로 복사해 좌석 외형(`0~11`)과 역할별 동시 실행 한도를 조정할 수 있습니다.

| 역할 (`role_id`)              | 좌석 수 | 배치 구역        | 기본 병렬 한도 | 주요 담당 업무                                       |
| ----------------------------- | :-----: | ---------------- | :------------: | ---------------------------------------------------- |
| **PM** (`pm`)                 |   1석   | 중앙 상단 단독석 |       1        | 복합 목표 분석, 하위 작업 DAG 계획 생성 및 결과 취합 |
| **Planner** (`planner`)       |   2석   | 중앙 위 1행      |       2        | 요구사항 정리, 구현 계획·설계 초안 작성              |
| **Researcher** (`researcher`) |   2석   | 중앙 위 2행      |       2        | 기술 조사, 정기 리서치 예약 회차 실행 및 브리핑 작성 |
| **Developer** (`developer`)   |   6석   | 중앙 아래 1~3행  |       6        | GitHub PR 코드 리뷰, 개발·리팩토링 작업 실행         |
| **QA** (`qa`)                 |   2석   | 프로젝트실 좌측  |       2        | 테스트 케이스·회귀 점검 및 품질 검증                 |
| **Editor** (`editor`)         |   2석   | 프로젝트실 우측  |       2        | 문서·보고서 편집 및 최종 정리                        |

## 시스템 아키텍처

```mermaid
flowchart LR
    User["관리자 브라우저 (PC / Mobile)"] --> Edge["Cloudflare Access + Tunnel"]
    Edge --> Web["web (Nginx 정적 UI + /api 프록시)"]
    Web --> API["api (FastAPI REST / SSE / Webhook)"]
    API <--> DB["SQLite (WAL 영속 큐 · 임대 · 이력)"]
    Migrate["migrate (Alembic 일회성 마이그레이션)"] --> DB
    DB <--> Worker["worker (단일 통합 병렬 워커 · 리뷰 · 전 역할 명령 · 정기 리서치)"]
    API <--> GitHub["GitHub App (OAuth · PR · Webhook)"]
    Worker <--> GitHub
    API <--> LLM["LLM 공급자 (NVIDIA · OpenAI · Gemini · EXAONE)"]
    Worker <--> LLM
    Worker <--> Search["웹 검색 (Tavily · Brave Search API)"]
```

## 기술 스택

| 영역         | 기술                                                | 용도                                                  |
| ------------ | --------------------------------------------------- | ----------------------------------------------------- |
| 프런트엔드   | React 19, TypeScript, Vite 8, PixiJS 8              | 2D 픽셀 오피스 캔버스, 반응형 작업·승인·설정 대시보드 |
| 백엔드       | Python 3.13, FastAPI, Pydantic, SQLAlchemy, Alembic | REST API, SSE 스트림, 병렬 워커, 마이그레이션         |
| 데이터 저장  | SQLite (WAL, `busy_timeout=5000`)                   | 영속 작업 큐, 실행 임대, 예약·시도 이력, 웹훅 멱등성  |
| 실시간 통신  | Server-Sent Events (SSE)                            | 작업 상태 변경 및 오피스 캐릭터 상태 실시간 동기화    |
| AI 모델      | NVIDIA Build, OpenAI, Google Gemini, EXAONE         | 역할별 주·예비 모델 호출, 폴백, `max_tokens` 제어     |
| 웹 검색      | Tavily API, Brave Search API                        | 전 모델 공용 다회전 웹 검색, 폴백 및 출처 첨부       |
| GitHub 연동  | GitHub App (OAuth PKCE, 설치 토큰, Webhook)         | 단일 관리자 인증, 허용된 저장소의 PR 리뷰·게시        |
| 배포 및 보안 | Docker Compose, Nginx, Cloudflare Tunnel·Access     | Linux `linux/amd64` 셀프호스팅 및 외부 접근 보호      |

## 빠른 시작 (로컬 개발)

### 사전 요구 사항

- Python 3.13 및 [`uv`](https://docs.astral.sh/uv/) 0.13 계열
- Node.js 24 및 [`pnpm`](https://pnpm.io/) 12 계열
- GitHub App 자격 증명(로그인·PR 연동) 및 실제 작업 실행에 사용할 LLM 공급자 API 키

아래 설정과 의존성 설치는 사용자가 직접 진행합니다. Bash 기준이며, 실행 단계마다 표시된 디렉터리를 사용합니다.

### 1. 설정 파일 준비

저장소 루트에서 로컬 DB의 상위 디렉터리 `data/`를 만들고, 아직 없는 설정 파일만 예제에서 복사합니다. 작업 실행에 사용할 공급자 키는 `secrets/providers.env`에 입력합니다. 실제 API 키와 자격 증명은 저장소에 커밋하지 않습니다.

```bash
mkdir -p data
test -f .env || cp .env.example .env
test -f config/repos.yaml || cp config/repos.example.yaml config/repos.yaml
test -f secrets/providers.env || cp secrets/providers.env.example secrets/providers.env
```

로컬 로그인은 `.env`에 `GITHUB_AUTH_LOCAL_DEV=1`, `GITHUB_APP_CLIENT_ID`, `GITHUB_APP_CLIENT_SECRET`, 관리자 계정의 숫자 ID(`GITHUB_AUTH_ADMIN_USER_ID`)를 설정합니다. `GITHUB_AUTH_REDIRECT_URI`와 GitHub App의 Callback URL에는 같은 주소(`http://localhost:5173/api/auth/github/callback`)를 지정합니다. PR 연동에 필요한 키와 저장소 허용 범위는 [GitHub App 설정](docs/operations/DEPLOYMENT_GUIDE.md#github-app-설정)을 참고하세요.

### 2. 백엔드 API 및 워커 실행 (`backend/` 디렉토리)

새 로컬 환경을 준비할 때 저장소 루트에서 아래 명령을 실행합니다. 마이그레이션에는 기본 로컬 SQLite DB를 사용합니다. 기존 운영 DB 업데이트 절차는 [서버 배포 가이드](docs/operations/DEPLOYMENT_GUIDE.md#업데이트와-데이터-유지)를 따릅니다.

```bash
cd backend

# 잠금 파일 기준 의존성 설치 및 로컬 DB 준비
uv sync --locked
uv run --no-sync alembic upgrade head

# API 서버 실행 (http://127.0.0.1:8000)
uv run --no-sync --env-file ../.env uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

실제 작업 처리를 확인하려면 별도 터미널의 `backend/`에서 [통합 워커](backend/app/workers/unified_worker.py)를 `--watch` 모드로 실행합니다. API와 워커는 모두 저장소 루트의 `.env`를 불러옵니다.

```bash
# 통합 워커 실행 (PR 리뷰 + 전체 역할 명령 + 정기 리서치)
uv run --no-sync --env-file ../.env python -m app.tasks.unified_worker --watch
```

특정 작업 유형을 단독으로 디버깅할 때는 같은 `uv run --no-sync --env-file ../.env` 옵션으로 `python -m app.tasks.review_worker --watch` 또는 `python -m app.tasks.command_worker --role <역할> --watch`를 실행합니다.

### 3. 프런트엔드 개발 서버 실행 (`frontend/` 디렉토리)

[프런트엔드 로컬 실행 가이드](frontend/README.md#로컬-실행)에 따라 잠금 파일 기준으로 의존성을 설치하고 개발 서버를 실행합니다. 로컬 GitHub 로그인은 브라우저에서 `http://localhost:5173`으로 접속합니다. 콜백 주소의 호스트와 포트는 `localhost:5173`으로 고정됩니다.

### 4. 테스트 및 빌드 검증

[CI](.github/workflows/ci.yml)는 `main`·`develop` 대상 PR과 `main` 푸시에서 아래 검사를 실행합니다. CI와 Docker 빌드는 uv `0.13` 계열과 pnpm `12` 계열을 사용하며, 프로젝트 의존성은 `uv.lock`과 `pnpm-lock.yaml`로 고정합니다. PR의 Checks 탭에서 `Backend checks`와 `Frontend checks` 결과를 확인합니다. 브라우저 실사용 검증은 PR 체크리스트에 별도로 기록합니다.

로컬에서는 위에서 준비한 환경에서 아래 명령을 실행합니다.

```bash
# 백엔드 단위 테스트 및 import 경계 (backend/ 디렉토리)
uv run --no-sync python -B scripts/check_import_boundaries.py
uv run --no-sync python -B -m unittest discover -s tests -v

# 프론트엔드 검증 (frontend/ 디렉토리)
node scripts/check-import-boundaries.mjs
pnpm run lint
node --test tests/apiClientLogging.test.mjs
pnpm run build
```

백엔드 검사는 모듈 초기화 시점의 Python import 순환과 `app/core/`의 상위 계층 참조를 검사합니다. 지연된 호환 호출의 동작은 기존 회귀 테스트로 확인합니다. 프론트엔드 검사는 타입을 포함한 정적 import·재노출의 순환, 공통 코드의 앱·기능 참조, 엔진의 React·HTTP 의존, 앱 셸의 기능 공개 진입점 사용을 검사합니다.

브라우저에서 확인할 시나리오와 이전 실행 기록은 [UI/UX 검증 가이드](docs/development/UI_UX_VERIFICATION.md#현행-검증-방법)를 참고하세요.

## 프로젝트 구조

```text
Pixel-Agent-Office/
├── backend/
│   ├── app/
│   │   ├── core/          # SQLite 엔진·프로젝트 경로·JSON 운영 로그
│   │   ├── infrastructure/github/  # GitHub App 인증·PR 조회·리뷰 게시
│   │   ├── infrastructure/llm/  # NVIDIA·OpenAI·Gemini·EXAONE 어댑터와 공용 공급자 키 저장소
│   │   ├── infrastructure/search/  # Tavily·Brave 검색, 결과 정제 및 폴백
│   │   ├── integrations/  # GitHub App 호환 import
│   │   ├── modules/agents/    # 에이전트 역할·좌석 설정
│   │   ├── modules/auth/  # GitHub OAuth PKCE·세션 및 Cloudflare Access 인증
│   │   ├── modules/office/    # 헬스체크·좌석 상태 조회·작업 SSE
│   │   ├── modules/operations/  # 작업 큐·실행 임대 상태 조회
│   │   ├── modules/orchestration/  # PM 계획·DAG 진행 및 결과 취합
│   │   ├── modules/permissions/  # 도구 권한 정책·요청·요구사항 변경안
│   │   ├── modules/projects/  # 허용 저장소 설정과 프로젝트·PR 조회 및 리뷰 접수
│   │   ├── modules/providers/ # 역할별 공급자·모델 설정 API
│   │   ├── modules/research/  # 웹 검색 설정 API와 명령·리뷰 공용 검색 파이프라인
│   │   ├── modules/reviews/  # 리뷰 실행·게시와 GitHub 웹훅 수신
│   │   ├── modules/scheduling/  # 정기 리서치 일정·회차·재시도
│   │   ├── modules/tasks/     # 작업 API·조회·저장, 상태 이력 및 역할 명령 실행
│   │   ├── tasks/         # 통합·명령·리뷰 워커 CLI 호환
│   │   ├── workers/       # 통합·개별 워커, 병렬 실행 루프, 임대 및 모델 폴백
│   │   └── main.py        # FastAPI 진입점 및 수명주기 로거 초기화
│   ├── migrations/        # Alembic SQLite 스키마 마이그레이션
│   └── tests/             # 단위·회귀·병렬 워커·운영 로그 테스트
├── frontend/
│   └── src/
│       ├── app/           # 앱 셸·헤더·워크스페이스·SSE/좌석 동기화 훅
│       ├── engine/world/  # PixiJS 15석 오피스 맵·가구·소품·캐릭터·A* 네비게이션
│       ├── features/      # 인증·오피스 캔버스·작업·리뷰·정기 리서치·모델 설정 UI
│       ├── shared/        # 공통 API 클라이언트·SSE 훅·경량 로그·UI 프리미티브
│       └── styles/        # 디자인 토큰·기본 리셋·컨트롤 스타일
├── config/                # 역할·공급자·저장소·웹 검색·스케줄러 YAML 예제 및 설정
├── secrets/               # 런타임 API 키 및 GitHub App 개인 키(Git 제외)
├── docs/                  # 배포·백업·UI/UX 아키텍처·디자인 시스템·커밋 규칙 문서
└── compose.yaml           # Linux x86-64 Docker Compose 배포 구성
```

## 서버 배포

Linux `linux/amd64` 서버에서 Docker Compose의 **4개 서비스(`migrate` 일회성, `api`, `worker`, `web`)**와 Cloudflare Tunnel·Access로 운영합니다. 최초 기동, 업데이트 순서, 롤백은 [서버 배포 가이드](docs/operations/DEPLOYMENT_GUIDE.md)를 따릅니다. 업데이트 전 백업과 시험 복원은 [백업 및 복구 가이드](docs/operations/BACKUP_AND_RECOVERY.md)에서 확인할 수 있습니다.

오피스 화면에서 Codex·Antigravity 공식 로그인을 시작하려면 운영 실행기 구성을 추가합니다. [구독 실행기와 오피스 로그인](docs/operations/DEPLOYMENT_GUIDE.md#구독-실행기와-오피스-로그인)

## 문서

[문서 색인](docs/README.md)에서 운영 가이드, 개발 규칙, UI 설계·검증 자료와 후속 확장 계획을 찾아볼 수 있습니다.
