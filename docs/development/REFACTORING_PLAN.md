# Pixel Agent Office — Refactoring Plan v1.1

작성일: 2026-12-21 | 상태: 단계별 리팩터링 계획 | 선행 문서: 본 문서 → Multi-Runtime Architecture v1.4

## 1. 목적과 범위

기능 변경 없이 백엔드 도메인 경계, 프론트엔드 기능 경계, PixiJS 엔진 책임을 정립한다. Codex/Gemini Runtime, Workspace, Preview 추가 전에 완료한다. 전체 재작성, 프레임워크 교체, DB 스키마 변경, UI 재디자인, 신규 인프라 도입은 제외한다.

근거: 공개 main의 파일 트리와 일부 백엔드 소스 검토. 전수 정적 분석 및 실행 검증은 아직 수행하지 않았다. R0에서 HEAD SHA와 실제 호출 관계를 확정한다.

## 2. 현행 진단

- BE: FastAPI, Python 3.13, SQLAlchemy, Alembic, SQLite WAL. tasks/에 명령, 리뷰, 권한, 계획, 예약, lease, worker가 혼재한다.
- FE: React 19, TypeScript, Vite 8, PixiJS 8. 이미 features/, shared/, engine/ 구조가 있으므로 전면 교체보다 내부 책임 분리가 우선이다.
- Compose: migrate, api, worker, web. 기존 명령 및 네트워크/볼륨 계약 유지.
- 15석 및 역할별 모델/병렬 제한, PM DAG, SSE, GitHub App, A/B/C 권한 유지.

| 우선 분석 파일 | 크기(바이트) | 분리 후보(전문 분석 후 확정) |
|---|---:|---|
| tasks/review_runner.py | 21394 | 리뷰 유스케이스, 정책, 외부 호출 |
| tasks/tasks_router.py | 20715 | HTTP 처리, 조회/명령 서비스 |
| provider_settings_router.py | 20360 | 설정 검증, 저장, 공급자 검증 |
| integrations/web_search.py | 18134 | 공급자 adapter, 응답 정규화 |
| tasks/command_runner.py | 15829 | claim, 실행, 결과 저장 |
| tasks/review_publication_repository.py | 14503 | DB 접근과 게시 정책 |
| WebSearchSettingsPanel.tsx | 25046 | 화면, 상태, API, 검증 |
| SchedulerLimitsPanel.tsx | 18779 | 설정 폼, 저장 hook |
| ModelSettings.tsx | 16755 | 화면 조합, 모델 설정 hook |
| officeSeatController.ts | 16151 | 좌석 상태, 이동, 렌더링 |
| RoleModelForm.tsx | 15058 | 입력 UI, 검증, 상태 |
| ModelSlotFields.tsx | 14208 | 슬롯별 UI 및 모델 선택 |

파일 크기는 검토 신호이지 결함의 증거가 아니다. 함수별 책임, 변경 빈도, 순환 의존, 테스트 난이도를 함께 분석한다.

## 3. 백엔드 목표 구조

Modular Monolith + 실용적 계층형 아키텍처. 외부 연동 및 실행 경계에만 port/adapter 적용. 모듈마다 빈 계층을 강제하지 않는다.

아래 트리는 초기 목표 구조다. 실제 이전 결과는 [이동 매핑](#31-이동-매핑)에 기록한다. 승인된 모듈 소유권, 이전 순서, 트랜잭션 및 호환 기준은 [ADR 0001](../adr/0001-module-boundaries-and-compatibility.md)에서 확인한다.

```text
backend/app/
  main.py                  # composition root
  core/                    # database, paths, config, logging, errors
  modules/
    auth/
    agents/
    office/
    projects/
    tasks/
    reviews/
    research/
    orchestration/
    permissions/
    providers/
    scheduling/
    operations/
  infrastructure/
    llm/
    github/
    search/
  workers/                 # unified, loop, leases, dispatch
  shared/                  # 좁은 범위의 순수 공통 타입/함수
```

복잡한 모듈 내부: router.py, schemas.py, service.py, repository.py, policies.py, ports.py, models.py 중 필요한 것만 생성. ORM 모델과 순수 도메인 객체는 구분하되 단순 CRUD에 중복 모델을 강제하지 않는다. 여러 유스케이스가 있는 경우 service/ 패키지로 분리한다.

의존성: router → service → domain/policy 및 port. repository/adapter는 port 구현. composition root에서 연결한다. 모듈 간 호출은 공개 service/contract로 제한하고 다른 모듈 repository 직접 호출을 피한다. 트랜잭션 소유권은 유스케이스에 둔다. 기존 원자적 claim/lease 갱신은 유지한다. core/shared는 업무 모듈에 의존하지 않는다. worker는 업무 유스케이스를 호출하며 도메인 정책을 복제하지 않는다.

### 3.1 이동 매핑

이전 경로는 R0 기준 `0d8602d`의 `backend/app/` 하위 경로다. 실제 위치는 R6-04 커밋 `4468eaa`에서 확인했다. 각 행의 작업 ID는 기존 [단계별 실행 계획](#6-단계별-실행-계획)과 연결된다.

| 단계 | 이전 경로 | 실제 위치와 책임 |
| --- | --- | --- |
| R2-01 | `database.py`, `paths.py`, `operational_log.py` | [core/](../../backend/app/core/)의 DB 엔진·루트 경로·운영 로그 |
| R2-02 | `integrations/`의 `llm.py`, `llm_providers.py`, `chat_completions.py`, `openai_api.py`, `gemini.py`, `nvidia.py`, `exaone.py`, `provider_secrets.py` | [infrastructure/llm/](../../backend/app/infrastructure/llm/)의 공급자 API 어댑터와 공용 키 저장소 |
| R2-03~04 | `integrations/`의 `github_app.py`, `github_pull_requests.py`, `github_review_publisher.py` | [infrastructure/github/](../../backend/app/infrastructure/github/). App 인증·설치 토큰은 `github_client.py`가 소유하며 기존 App import는 R5 호환 범위에 포함 |
| R2-05~06 | `integrations/web_search.py` | [infrastructure/search/](../../backend/app/infrastructure/search/)의 검색 실행 조합, 공급자 호출 및 응답 가공 |
| R2-07 | `auth/`의 접근 설정·검증 및 GitHub OAuth | [modules/auth/](../../backend/app/modules/auth/). 외부 GitHub PR 연동은 GitHub 인프라 경계에 유지 |
| R2-22 | `projects/`의 프로젝트 라우터·저장소 설정 | [modules/projects/](../../backend/app/modules/projects/)의 허용 저장소 및 수동 리뷰 접수 |
| R2-08 | `agent_settings.py`, `office_router.py`, `operations_router.py` | [modules/agents/](../../backend/app/modules/agents/), [modules/office/](../../backend/app/modules/office/), [modules/operations/](../../backend/app/modules/operations/)가 각각 역할·좌석, 오피스·SSE, 큐·임대 조회 담당 |
| R2-09~10 | `provider_settings.py`, `provider_settings_router.py` | [modules/providers/](../../backend/app/modules/providers/)의 공급자 설정·스키마·유스케이스 |
| R2-09·11·18~19 | `search_settings.py`, `search_settings_router.py`, `tasks/web_search_pipeline.py` | [modules/research/](../../backend/app/modules/research/)의 웹 검색 정책, 공용 파이프라인과 검색 이력 |
| R2-12~13·20~21 | `tasks/`의 `tasks_router.py`, `task_schemas.py`, `task_query_repository.py`, `task_repository.py`, `task_history.py`, `command_repository.py`, `command_runner.py` | [modules/tasks/](../../backend/app/modules/tasks/)의 HTTP·조회·등록·명령 실행·결과 저장. 실행 공통 제어는 `workers/` |
| R2-14 | `tasks/`의 `permission_repository.py`, `tool_permissions.py`, `change_request_repository.py` | [modules/permissions/](../../backend/app/modules/permissions/)의 도구 권한 및 변경안 |
| R2-15~16 | `tasks/`의 `review_runner.py`, `review_*_repository.py`, `review_batches.py`, `external_execution_repository.py`, `github_webhook_repository.py` 및 `integrations/github_webhook.py` | [modules/reviews/](../../backend/app/modules/reviews/)의 리뷰·게시 서비스 및 웹훅. `/api/webhooks/github` 유지 |
| R2-17 | `tasks/plan_repository.py` | [modules/orchestration/](../../backend/app/modules/orchestration/)의 PM DAG 저장·진행·집계 |
| R2-23 | `tasks/`의 `research_schedule*`, `research_scheduler.py`, `research_retry_repository.py`, `scheduler_settings.py` | [modules/scheduling/](../../backend/app/modules/scheduling/)의 예약·회차·재시도·실행 한도. 검색은 `modules/research/` |
| R2-20~21 | `tasks/`의 `unified_worker.py`, `command_worker.py`, `review_worker.py`, `worker_loop.py`, `task_leases.py`, `model_execution.py` | [workers/](../../backend/app/workers/)의 실행 루프·분배·점유·임대·모델 실행. 모델 설정은 `modules/providers/`, 기존 CLI는 `app.tasks`에서 유지 |

FastAPI 진입점 `app.main:app`과 [워커 CLI 세 종류](../../backend/app/tasks/), [GitHub App 호환 import](../../backend/app/integrations/github_app.py)는 유지했다. R5-01에서 임시 import 호환 모듈과 프론트엔드의 이전 모델 설정 경로·미사용 타입 재노출을 승인 범위에 따라 제거했다. 호출처 대조와 제거 기준은 [ADR 0001의 호환 기간](../adr/0001-module-boundaries-and-compatibility.md#이전-순서와-호환-기간)에 기록한다.

R2-01 이후 DB 엔진, 루트 경로, 운영 로그의 구현은 `backend/app/core/`에 있다. `backend/alembic.ini`와 `data/pixel-agent-office.sqlite`의 기준 위치는 기존과 같다.

R2-02에서 LLM 계약, 레지스트리, HTTP 전송, 4개 공급자 어댑터와 공용 키 저장소를 `backend/app/infrastructure/llm/`으로 옮겼다. 모델 호출과 웹 검색은 이 공용 키 저장소를 사용한다.

R2-03에서 GitHub App 인증·PR 조회·리뷰 게시 구현을 `backend/app/infrastructure/github/`로 옮겼다. R2-04부터 PR 조회·게시와 프로젝트 조회는 [`github_client.py`](../../backend/app/infrastructure/github/github_client.py)의 App 인증·설치 토큰·HTTP 클라이언트를 사용한다. `github_app.py`에서 기존 인증 및 PR 심볼을 호환 제공한다. 웹훅 수신은 [리뷰 모듈의 라우터](../../backend/app/modules/reviews/github_webhook.py)가 `/api/webhooks/github`에서 처리한다.

R2-05에서 웹 검색 구현을 [`infrastructure/search/web_search.py`](../../backend/app/infrastructure/search/web_search.py)로 옮겼다. 검색 설정 라우터와 작업 검색 파이프라인은 새 경로를 사용한다.

R2-06에서 Tavily·Brave의 HTTP 요청과 응답 변환을 [`providers.py`](../../backend/app/infrastructure/search/providers.py)로 분리했다. [`content.py`](../../backend/app/infrastructure/search/content.py)는 URL·텍스트 정제와 본문 절단을, [`formatting.py`](../../backend/app/infrastructure/search/formatting.py)는 프롬프트 참고 자료와 마크다운 출처 생성을, [`models.py`](../../backend/app/infrastructure/search/models.py)는 검색 결과·본문·오류 타입을 담당한다. `web_search.py`는 검색 실행 시 설정 기본값, 공급자 폴백, URL별·전체 본문 예산 및 요청 추적을 적용한다.

R2-07에서 GitHub OAuth 라우터·관리자 세션과 Cloudflare Access 설정·검증 모듈을 [`modules/auth/`](../../backend/app/modules/auth/)로 옮겼다. FastAPI 라우터 조립과 세션 검증 호출자는 새 경로를 사용한다. `/api/auth/github/*`의 경로와 응답, 세션 쿠키 및 CSRF 검증 방식은 기존과 같다.

R2-22에서 프로젝트·PR 조회와 수동 리뷰 접수 라우터 및 허용 저장소 설정 로더를 [`modules/projects/`](../../backend/app/modules/projects/)로 옮겼다. FastAPI 조립, 작업 라우터, GitHub 연동과 리뷰 워커는 새 경로를 사용한다. `config/repos.yaml`의 위치와 형식, GitHub App 설치 범위 검사 및 `/api/projects` 하위 API 계약은 기존과 같다.

R2-08에서 역할·좌석 설정을 [`modules/agents/`](../../backend/app/modules/agents/)로, 헬스체크·좌석 상태·작업 SSE를 [`modules/office/`](../../backend/app/modules/office/)로, 작업 큐·실행 임대 상태를 [`modules/operations/`](../../backend/app/modules/operations/)로 옮겼다. `config/agents.yaml`, 15개 좌석 ID, 기존 HTTP·SSE 계약을 유지한다.

R2-09에서 공급자·모델 설정과 라우터를 [`modules/providers/`](../../backend/app/modules/providers/)로, 웹 검색 정책 설정과 라우터를 [`modules/research/`](../../backend/app/modules/research/)로 옮겼다. `/api/model-settings`와 `/api/search-settings`의 계약, YAML 기본값·저장 위치, 공용 키 저장소를 유지한다. 역할별 실행 한도는 에이전트 설정에서, 전역·모델별 한도는 스케줄러 설정에서 계속 관리한다.

R2-10에서 모델 설정 조회, 키 검증·저장, 모델 목록·응답 확인, 역할 모델·실행 한도 변경을 [`providers/service.py`](../../backend/app/modules/providers/service.py)로 분리했다. [`providers/schemas.py`](../../backend/app/modules/providers/schemas.py)는 요청·응답 모델을 정의한다. [`provider_settings_router.py`](../../backend/app/modules/providers/provider_settings_router.py)는 인증·CSRF, HTTP 상태 코드 변환, 운영 이벤트를 담당한다. 서비스는 기존 YAML 원자 저장 함수와 공용 키 저장소를 사용한다.

R2-11에서 웹 검색 설정 조회, 키 검증·저장, 테스트 검색, 역할별 정책 저장을 [`research/service.py`](../../backend/app/modules/research/service.py)로 분리했다. [`research/schemas.py`](../../backend/app/modules/research/schemas.py)는 요청·응답과 본문 추출·다회전 예산 검증을 담당한다. [`search_settings_router.py`](../../backend/app/modules/research/search_settings_router.py)는 인증·CSRF, HTTP 상태 코드 변환, 운영 이벤트를 처리한다. 기존 `config/search.yaml` 기본값과 원자 저장 방식을 유지한다.

R2-12에서 작업 라우터·스키마와 작업 조회·저장·상태 이력·명령 저장소를 [`modules/tasks/`](../../backend/app/modules/tasks/)로 옮겼다. FastAPI 조립, 오피스 SSE, 프로젝트 리뷰 접수와 작업 워커는 새 경로를 사용한다. `/api/tasks` 하위 API, 작업 요약·검색 trace, 상태 변경과 이력 삽입의 트랜잭션 및 `/api/events`의 커서 동작을 유지한다.

R2-13에서 작업 목록·상세·PM 계획 조회, 명령 등록과 우선순위 변경을 [`tasks/service.py`](../../backend/app/modules/tasks/service.py)로 분리했다. 명령과 역할을 검증한 뒤 프로젝트를 지정한 요청에 한해 접근 가능한 저장소를 조회한다. [`tasks_router.py`](../../backend/app/modules/tasks/tasks_router.py)는 인증·CSRF와 HTTP 오류 매핑을 담당한다. 작업 목록과 오피스 SSE 스냅샷은 기존 작업 요약 변환을 공유한다.

R2-14에서 A/B/C 도구 정책과 임시 권한 요청·결정, 요구사항 변경안 결정·후속 선택 저장소를 [`modules/permissions/`](../../backend/app/modules/permissions/)로 옮겼다. 작업 라우터와 워커는 새 경로를 사용한다. 상태 전이와 이력 삽입의 트랜잭션, 중단 선택 시 임시 권한 만료, 기존 HTTP 계약을 유지한다.

R2-15에서 리뷰 실행·배치·저장, 게시 예약·결과, 웹훅 수신·전달 이력 구현을 [`modules/reviews/`](../../backend/app/modules/reviews/)로 옮겼다. 기존 리뷰 워커와 `/api/webhooks/github`를 유지한다. 웹훅 전달 ID와 PR HEAD·정책 버전의 중복 확인, 리뷰 등록은 기존 쓰기 트랜잭션을 공유한다.

R2-16에서 자동·수동 게시 정책과 외부 실행의 예약·게시·재조정을 [`publication_service.py`](../../backend/app/modules/reviews/publication_service.py)로 분리했다. 리뷰 실행기는 보고서를 생성하거나 준비된 보고서를 복구한 뒤 게시 서비스에 전달한다. 저장소는 스냅샷·게시 결과의 쓰기 트랜잭션을 소유하고, 작업 라우터는 수동 게시의 인증·CSRF와 HTTP 오류 변환을 담당한다.

R2-17에서 PM 계획 스키마와 하위 작업 부착·진행·집계를 [`modules/orchestration/plan_repository.py`](../../backend/app/modules/orchestration/plan_repository.py)로 옮겼다. 작업 API와 명령 워커는 새 경로를 사용하며, 하위 작업 완료·실패와 부모 집계는 기존 연결과 상태 이력을 사용한다.

R2-23에서 정기 리서치 예약 API·정의·회차·재시도 및 실행 한도 설정을 [`modules/scheduling/`](../../backend/app/modules/scheduling/)로 옮겼다. 기존 `/api/research-schedules` 경로, 현지 날짜와 유예 시간 계산, 재시도 지연 및 `config/scheduler.yaml`의 위치를 유지한다.

R2-18에서 명령·리뷰가 공유하는 검색 실행을 [`modules/research/web_search_pipeline.py`](../../backend/app/modules/research/web_search_pipeline.py)로 옮겼다. 기존 검색 모드, 역할 기본값, 질의·본문 추출 예산, 출처와 작업 상세의 검색 이력 계약을 유지한다.

R2-19에서 검색 계획·충분성 평가 응답 파싱과 검색어 중복 제거를 [`search_queries.py`](../../backend/app/modules/research/search_queries.py)로 분리했다. 파이프라인은 정제된 검색어에 남은 예산을 적용하고 실행 결과에 중단 사유를 기록한다. [`search_trace.py`](../../backend/app/modules/research/search_trace.py)는 모드·상태 타입과 저장용 JSON을 정의한다. 작업 상세 스키마는 이력 타입을 직접 참조하며 명령·리뷰 실행기는 기존 저장 경계에서 이력을 직렬화한다.

R2-20에서 역할 명령 실행을 [`modules/tasks/command_runner.py`](../../backend/app/modules/tasks/command_runner.py)로, 통합·개별 워커와 공용 루프·임대·모델 실행을 [`workers/`](../../backend/app/workers/)로 옮겼다. 기존 `app.tasks` 워커 CLI 세 종류는 각 워커의 `main()`을 실행한다. Compose 워커 명령과 Alembic head `0020`을 유지한다.

R2-21에서 [통합 레인 분배](../../backend/app/workers/unified_dispatch.py)를 워커 CLI에서 분리했다. [공통 점유 트랜잭션](../../backend/app/workers/task_claim.py)은 명령·리뷰의 만료 임대 복구와 다음 작업의 점유 및 이력을 같은 연결에 묶는다. [명령 결과 저장](../../backend/app/modules/tasks/command_outcome.py)은 별도 쓰기 트랜잭션에서 동일한 임대 토큰을 검증하고 후속 PM 단계 또는 리서치 재시도 상태를 작업 이력과 함께 반영한다.

## 4. 프론트엔드 목표 구조

```text
frontend/src/
  app/             # App, layouts, providers, navigation
  pages/           # 실제 화면 조합이 필요한 경우에만
  features/
    auth/ office/ tasks/ reviews/ research/ projects/
    settings/
      model/ scheduler/ web-search/
  entities/        # 여러 feature가 공유하는 task/agent/project/provider 모델
  engine/
    core/ world/ characters/ navigation/ rendering/
  shared/
    api/ ui/ hooks/ log/ utils/ types/
  styles/
  main.tsx
```

Feature 내부는 components/, hooks/, api/, types.ts, validation.ts, index.ts 중 필요한 것만 둔다. app/pages → features → entities/shared 방향. engine은 React와 HTTP를 알지 않으며 office feature의 bridge가 상태/이벤트를 전달한다. 다른 feature 내부 deep import 대신 공개 API 사용. shared에 도메인 로직을 밀어 넣지 않는다. 기존 CSS 토큰, 모바일 UX, 라우팅 방식은 유지한다.

위 트리는 초기 목표다. 아래 표는 `frontend/src/` 기준의 이전 경로와 R3~R4 이후 실제 배치를 기록한다.

| 단계 | 이전 경로·책임 | 실제 위치와 책임 |
| --- | --- | --- |
| R3-01~02 | `features/settings/`의 `ModelSettings.tsx`, `RoleModelForm.tsx`, `ModelSlotFields.tsx` | [features/settings/model/](../../frontend/src/features/settings/model/)의 화면·API·입력 상태·검증 |
| R3-03 | `features/settings/SchedulerLimitsPanel.tsx` | [features/settings/scheduler/](../../frontend/src/features/settings/scheduler/)의 전역·모델·역할 실행 한도 |
| R3-04 | `features/settings/WebSearchSettingsPanel.tsx` | [features/settings/web-search/](../../frontend/src/features/settings/web-search/)의 키·정책·예산 입력과 API |
| R3-05~06·08 | `shared/api/apiClient.ts`, `app/WorkspaceView.tsx`, `features/reviews/ReviewTaskDetail.tsx` | [공용 HTTP 처리](../../frontend/src/shared/api/apiClient.ts) 유지. [작업 기능](../../frontend/src/features/tasks/)에 명령·목록·공통 상세를 두고 리뷰 동작은 [리뷰 기능](../../frontend/src/features/reviews/)에서 소유. 앱 조합 타입은 [appTypes.ts](../../frontend/src/app/appTypes.ts)에 분리 |
| R3-07 | `features/research/ResearchSchedules.tsx`의 예약·회차 조합 | [features/research/](../../frontend/src/features/research/) 내부에서 예약 API, 폼·목록·회차 훅으로 분리 |
| R4-01 | `app/useOfficeWorkspaceSync.ts`와 `features/office/OfficeCanvas.tsx`의 오피스 상태 전달 | [워크스페이스 조합](../../frontend/src/app/useOfficeWorkspaceSync.ts)은 유지. 좌석 조회와 [Pixi 장면 연결](../../frontend/src/features/office/useOfficeSceneBridge.ts)은 오피스 기능에서 담당 |
| R4-02 | `engine/world/officeSeatController.ts`의 상태 계산·렌더링 | [좌석 상태](../../frontend/src/engine/world/officeSeatState.ts), [좌석 시각화](../../frontend/src/engine/world/officeSeatVisuals.ts), [이동 경로](../../frontend/src/engine/world/officeNavigation.ts) 분리 |
| R4-03 | `engine/world/`의 `createFurnitureLayout.ts`, `officeDecorRooms.ts` | [가구 배치](../../frontend/src/engine/world/officeFurniturePlacements.ts), [소품 배치](../../frontend/src/engine/world/officeDecorPlacements.ts)와 생성 함수 분리 |
| R4-04 | `features/office/OfficeCanvas.tsx`의 Pixi 초기화·해제, `bindOfficeViewport.ts`의 입력 수명주기 | [캔버스 마운트](../../frontend/src/features/office/mountOfficeCanvas.ts)와 [뷰포트 입력](../../frontend/src/features/office/bindOfficeViewport.ts)에서 자원 정리 |

R3-01에서 [모델 설정 화면·공급자 키 카드·역할별 모델 입력·검증·CSS](../../frontend/src/features/settings/model/)를 같은 기능 경로로 옮겼다. 앱 셸은 `features/settings/model`의 공개 진입점을 사용한다. 실행 한도와 웹 검색 패널은 모델 설정의 하위 탭에 연결한다.

R3-02에서 [모델 설정 API](../../frontend/src/features/settings/model/modelSettingsApi.ts)와 공급자별 조회·키 변경·역할 폼 훅을 분리했다. 카탈로그는 공급자별 최신 응답만 반영하며, 폼을 떠났을 때 이전 응답 테스트를 취소한다. 저장 요청은 완료되면 원래 공급자나 역할의 설정에 반영한다.

R3-03에서 [실행 한도 설정](../../frontend/src/features/settings/scheduler/)에 전역·모델 패널, 역할 카드와 관련 CSS를 모았다. 각 폼 훅은 입력 초안·숫자 범위·저장 피드백을 관리하며, 저장을 마치면 모델 설정 화면의 해당 스냅샷을 갱신한다. 전역·모델 저장과 역할 저장의 기존 요청과 액션 헤더를 유지한다.

R3-04에서 [웹 검색 설정](../../frontend/src/features/settings/web-search/)에 공급자 키 카드, 정책 폼(기본·본문 추출·다회전·역할별 기본 모드), API·검증·훅과 기존 CSS를 분리했다. 작업·리뷰·정기 리서치의 역할별 기본 모드 조회도 같은 검색 설정 조회 API를 사용하며, 기존 경로·액션 헤더·예산 제약과 접근성 속성을 유지한다.

R3-05에서 [작업 API](../../frontend/src/features/tasks/tasksApi.ts)와 [명령 폼 훅](../../frontend/src/features/tasks/useTaskCommandForm.ts)에 명령 등록, 목록(`limit=20`), 요약 카운트(`limit=100`), PM 계획 조회 계약을 모았다. [작업 기능 진입점](../../frontend/src/features/tasks/index.ts)을 통해 워크스페이스와 헤더 타입을 연결하고 기존 `shared/api` transport와 SSE 갱신 계약을 유지한다.

R3-06에서 기존 `ReviewTaskDetail`의 공통 작업 상세 조회·헤더·우선순위·검색 trace 검증을 [작업 상세 뷰](../../frontend/src/features/tasks/TaskDetailView.tsx)·[상세 훅](../../frontend/src/features/tasks/useTaskDetail.ts)·[상세 검증](../../frontend/src/features/tasks/taskDetailValidation.ts)으로 옮겨 `features/tasks/` 소유로 정리했다. PR 리뷰 대상 선택, 권한·변경안 결정과 GitHub 리뷰 게시는 `features/reviews/`에 유지하고 두 기능 간 순환 import를 제거했다.

R3-07에서 [정기 리서치 기능](../../frontend/src/features/research/)의 공개 진입점과 [예약 API](../../frontend/src/features/research/researchScheduleApi.ts) 경로 빌더·래퍼를 정비하고, [등록 폼 훅](../../frontend/src/features/research/useResearchScheduleForm.ts)·[목록 훅](../../frontend/src/features/research/useResearchScheduleList.ts)·[회차 타임라인 훅](../../frontend/src/features/research/useResearchRunTimeline.ts)으로 입력·변경 요청 취소·SSE 및 주기 재조회 상태를 분리했다.

R3-08에서 [앱 조합 타입](../../frontend/src/app/appTypes.ts)으로 `OfficeStagePanel`↔`WorkspaceView` 타입 순환과 앱 훅의 화면 역참조를 해소했다. `App.tsx`와 `app/`은 [auth](../../frontend/src/features/auth/index.ts)·[office](../../frontend/src/features/office/index.ts)·[tasks](../../frontend/src/features/tasks/index.ts)·[research](../../frontend/src/features/research/index.ts)·[settings/model](../../frontend/src/features/settings/model/index.ts) 공개 진입점만 참조하며, 전체 프런트엔드 정적 그래프에서 순환 0건과 `shared/`·`engine/`의 도메인 참조 0건을 확인했다.

PixiJS 생명주기(create/destroy), ticker, listener, texture ownership, resize, 모바일 터치, 좌석 이동을 회귀 검증한다. 프레임별 React 상태 갱신은 피한다.

## 5. 코드 규칙과 품질 게이트

- Python 100~300줄, React 100~250줄, 함수 20~50줄 권장. 500줄 파일 및 10~15개 이상 파일이 있는 디렉터리는 검토하되 기계적 분할 금지.
- 순환 import 금지, 명시적 타입, 도메인 명칭 사용, side effect 경계 명확화.
- router/UI에 DB 및 복합 비즈니스 정책을 넣지 않는다. 공통 오류 매핑과 로그 redaction 유지.
- 기존 lint/typecheck/test 명령을 R0에서 확인하고 CI에서 실행한다. 신규 도구는 기존 도구가 부족할 때만 도입(Ruff, import-linter, ESLint 경계 규칙 등 후보).
- API OpenAPI 계약, SSE 이벤트명/필드, 설정 YAML, DB migration head, UI 동작을 기준선과 비교한다. 비밀정보는 테스트 fixture에 포함하지 않는다.
- 파일 이동, 업무 로직 추출, UI·엔진 이전의 검증 및 회귀 발생 시 복귀 기준은 [ADR 0001 검증 기준](../adr/0001-module-boundaries-and-compatibility.md#검증-기준과-복귀-조건)을 적용한다.
- AGENTS.md에 모듈 경계, 검증 명령, 금지 사항, 작업 범위, 승인 기준을 기록한다. 기존 파일이 있으면 병합하고 덮어쓰지 않는다.

## 6. 단계별 실행 계획

### R0 — 코드·문서 기준선 및 정적 분석
- [ ] 전체 문서 목록, 내용, 참조 관계 및 실제 코드와의 불일치 조사(§10)
- [ ] HEAD SHA, clean working tree, 테스트/빌드 명령, 현재 실패 목록 기록
- [ ] 파일별 LOC, 함수 복잡도, import graph, 순환 참조, 중복 및 DB 트랜잭션 소유권 조사
- [ ] OpenAPI/SSE/YAML/DB migration/Compose 계약 및 UI 주요 화면 기록
- [ ] 실제 테스트 DB 백업/복원 검증(운영 DB 직접 테스트 금지)
- 완료: 변경 전 기준선과 파일별 이동표 확정. 실패 테스트는 원인/예외 승인 기록.

### R1 — 아키텍처 및 문서 기준 확정
- [ ] 모듈 책임과 의존성 규칙 확정, ADR 및 AGENTS.md 갱신
- [ ] 문서 소유권, 파일명, 이동표, 통합·삭제 승인 범위 확정
- [ ] PR 단위 작업 분할, 호환 shim 및 rollback 전략 결정
- 완료: 사용자 승인 및 경계 검증 규칙 확정.

### R2 — 백엔드 이전
- [ ] core 및 infrastructure부터 이동, import 호환 검증
- [ ] agents/providers/projects/auth/office 등 독립 모듈 이전
- [ ] tasks/reviews/research/scheduling/orchestration/permissions 순서로 책임 추출(실제 의존성에 따라 조정)
- [ ] worker/lease/claim/결과 저장 경계 정리
- [ ] 각 PR마다 API 계약 및 관련 테스트 비교
- 완료: 기존 동작 동일, 순환 import 없음, 중복 worker/queue 없음.

### R3 — 프론트엔드 이전
- [ ] settings 하위 기능 분리, API transport와 endpoint 분리
- [ ] tasks/reviews/research/office 내부 UI와 상태/검증 분리
- [ ] 공유 entity 및 공개 import 경계 정리
- 완료: typecheck/build 및 기존 화면·모바일 동작 정상.

### R4 — PixiJS 엔진
- [ ] 상태 bridge, 이동, 좌석, 렌더링 책임 분리
- [ ] mount/unmount 및 listener/ticker 해제 검증
- 완료: 15석, 캐릭터 이동, SSE 상태 반영, 화면 전환 정상.

### R5 — 품질 정비
- [x] R5-01 호출처 확인 및 승인된 임시 호환 모듈·타입 재노출 제거
- [x] R5-02 모듈 경계·권한 결정 롤백·API 오류 로그 회귀 검증 보강
- [x] R5-03 [CI](../../.github/workflows/ci.yml)에 기존 테스트·lint·타입 검사·빌드 및 import 경계 검사 연결
- 완료: 기준선 대비 회귀 없음, 신규 경계 위반 없음.

### R6 — 기존 문서 전반 리팩터링
- [ ] R0 목록과 R1 승인 이동표에 따라 기존 문서 내용 검토 및 실제 이동·이름 변경·최신화 수행
- [ ] 최종 코드, 설정, UI, Docker, DB, 테스트에 맞춰 설명과 명령 예시 수정
- [ ] 중복 내용 통합, README 및 모든 참조 링크 갱신, 기존 운영 지식 보존
- [ ] 계획과 현행 구현 구분, 승인 없는 삭제 금지, 문서 변경표 작성
- 완료: §10 문서 인수 기준 충족 및 사용자 검토.

### R7 — 통합 회귀 및 배포·문서 정합성 검증
- [ ] R7-01~02에서 로컬 백엔드 계약과 PC·모바일 브라우저 동작을 기준선과 비교
- [ ] R7-03에서 로컬 검수 결과를 확인한 뒤, 사용자가 실제 운영 서버에 배포하고 기동 및 주요 기능을 검증
- [ ] R7-04에서 문서 링크·경로·명령·설정과 실제 배포·검수 결과를 대조
- 완료 기준은 기존 설정과 데이터로 운영 서비스가 정상 기동하고, 로컬에서 확인한 핵심 흐름이 운영에서도 동작하는 것이다.

**R7-03 운영 배포 및 검증 순서**

1. 운영자가 대상 커밋과 현재 이미지 ID를 기록하고 실행 중인 작업을 정리한 뒤 업데이트 전 백업을 만든다. 이번 R7 검수에서는 시험 복원과 이전 버전 롤백 시연을 인수 범위에서 제외한다.
2. 운영자가 [업데이트 절차](../operations/DEPLOYMENT_GUIDE.md#업데이트와-데이터-유지)에 따라 Compose 설정과 이미지 빌드를 확인한다. 기존 API와 워커를 정지한 상태에서 `web`을 기동해 `migrate`의 성공 종료, `api` 헬스체크와 웹 접속을 확인한다.
3. 운영 도메인에서 Cloudflare Access, 관리자 GitHub 로그인, 기존 작업·설정 조회를 확인한 뒤 `worker`를 시작한다. 사용자 확인용 작업 한 건의 처리 결과, SSE 상태 갱신, 큐 상태와 운영 로그를 확인한다. [배포 검증](../operations/DEPLOYMENT_GUIDE.md#배포-검증) · [운영 상태와 로그](../operations/DEPLOYMENT_GUIDE.md#운영-상태와-로그-확인)
4. 배포 커밋과 서비스별 결과를 R7 기록에 남긴다. 기동이나 검증에 실패하면 해당 단계에서 진행을 멈추고 실패 증거를 남긴다.

### R8 — 기준선 승인
- [ ] 문서 최종 이동표, 검증 결과, 미해결 사항 및 사용자 승인 기록
- [ ] 실제 최종 트리, 파일 이동표, ADR, 테스트 결과, HEAD SHA 기록
- [ ] Multi-Runtime v1.4의 목표 경로를 실제 최종 경로에 대조
- 완료: 사용자 승인 후에만 신규 Runtime 개발 착수.

## 7. 인수 테스트

1. 기존 REST/OpenAPI 계약 동일. 2. SSE 이벤트 계약 동일. 3. 기존 YAML 읽기/저장. 4. 기존 DB migration head 및 데이터 유지. 5. GitHub 인증/웹훅. 6. PR 리뷰 및 게시 승인. 7. A/B/C 권한. 8. 일반 명령. 9. PM DAG 의존성. 10. 예약 리서치/재시도. 11. 역할/모델/전역 병렬 제한. 12. lease 만료/중복 방지. 13. API 공급자 4종의 mock 회귀. 14. 오류/로그 redaction. 15. 15석 상태 및 이동. 16. 모바일 UI. 17. 설정 폼 검증. 18. PixiJS 재마운트 자원 정리. 19. 운영 Compose 기동·헬스체크 및 핵심 기능 확인. 20. 이전 이미지/코드로 rollback(이번 R7 검수 범위 제외). 실제 외부 API 호출은 승인된 smoke test로 별도 수행.

## 8. 작업 운영 규칙

각 PR은 단일 책임을 대상으로 한다. 이동만 하는 커밋과 로직 변경 커밋을 구분하고 변경 파일, 테스트 결과, 남은 위험을 기록한다. 실패 시 해당 단계 중단 및 사용자에게 rollback/revert 절차 안내. 신규 기능과 섞지 않는다. 모든 staging/commit/push/merge 및 설치 명령은 사용자가 직접 실행한다. 에이전트는 권장 명령과 커밋 메시지만 제공한다. 운영 배포는 별도 승인. Codex는 R0 분석 결과를 먼저 제출하고 R1 승인 후 구현한다.

## 9. 문서 체계 및 출처

현행 문서의 탐색은 [문서 색인](../README.md)에서 시작한다. 단계별 범위와 인수 기준은 이 문서에서 관리하며, 경계·호환 결정은 [ADR 0001](../adr/0001-module-boundaries-and-compatibility.md)에 기록한다. [멀티 런타임 아키텍처](../architecture/MULTI_RUNTIME_ARCHITECTURE.md)는 R8 사용자 승인 이후 적용할 확장 계획이다.

- https://github.com/kkukdev/Pixel-Agent-Office/tree/main/backend/app
- https://github.com/kkukdev/Pixel-Agent-Office/tree/main/frontend/src
- https://github.com/kkukdev/Pixel-Agent-Office/blob/main/compose.yaml
- https://github.com/kkukdev/Pixel-Agent-Office/blob/main/backend/app/tasks/unified_worker.py

## 10. 기존 문서 리팩터링 상세 계획

문서 리팩터링은 코드 리팩터링과 동등한 필수 범위다. R0에서 기존 문서 전문을 읽고 HEAD 기준 실제 코드와 대조하며 R2~R5에서도 변경된 경로와 계약을 관련 문서에 반영한다. R6에서 전반 정비를 완료한다.

### 10.1 문서 이동 및 소유권 변경표

R0 기준 `0d8602d`의 추적 문서 14개와 R1에서 승인한 신규 문서 2개를 `4468eaa` 및 R6-05 변경본과 대조했다. 아래의 실제 경로는 승인된 배치와 일치한다. 작업 이력에는 이전 경로를 보존하며 현재 안내는 실제 경로를 사용한다. Alembic의 확장자 없는 README와 에셋 라이선스는 원래 위치를 유지했다.

| 이전 경로 | 실제 경로 | 처리·상태 | 소유 내용과 확인 근거 |
| --- | --- | --- | --- |
| `README.md` | [README.md](../../README.md) | R6-04 갱신 · 현행 | 제품 소개·로컬 시작·검증 명령. CI, 설정 예제, API·워커 진입점과 대조 |
| `frontend/README.md` | [frontend/README.md](../../frontend/README.md) | R6-04 갱신 · 현행 | 프런트 개발·검증. [Vite 프록시](../../frontend/vite.config.ts), [패키지 스크립트](../../frontend/package.json)와 대조 |
| `AGENTS.md` | [AGENTS.md](../../AGENTS.md) | R1-03·R6-03 링크 갱신 · 현행 | 한국어 주석, 설치·Git 권한과 승인 규칙. ADR 및 커밋 컨벤션 참조 대조 |
| `docs/development/REFACTORING_PLAN.md` | [리팩터링 계획](REFACTORING_PLAN.md) | R6-05 갱신 · 선행 계획과 근거 | R0~R8의 범위 및 인수 기준, 이전·실제 경로와 본 변경표 |
| `docs/architecture/MULTI_RUNTIME_ARCHITECTURE.md` | [멀티 런타임 아키텍처](../architecture/MULTI_RUNTIME_ARCHITECTURE.md) | R6-05 경로 대조 · 후속 계획 | 현행 재사용 접점과 미구현 Runner·Workspace·Preview 계획. R8 승인 후 착수 |
| `docs/BACKUP_RESTORE.md` | [docs/operations/BACKUP_AND_RECOVERY.md](../operations/BACKUP_AND_RECOVERY.md) | R6-01 이동 · 현행 | WAL·체크섬·권한·시험/운영 복원 절차. [합성 WAL 복원 기록](../operations/BACKUP_AND_RECOVERY.md#복원-검증-범위) |
| `docs/DEPLOYMENT.md` | [docs/operations/DEPLOYMENT_GUIDE.md](../operations/DEPLOYMENT_GUIDE.md) | R6-01 이동 · 현행 | 4서비스·GitHub·Cloudflare·헬스체크·업데이트·롤백. [Compose](../../compose.yaml)·[Nginx](../../infra/nginx/default.conf)와 대조 |
| `docs/DESIGN_SYSTEM.md` | [docs/architecture/DESIGN_SYSTEM.md](../architecture/DESIGN_SYSTEM.md) | R6-02 이동 · 현행 | 토큰·픽셀 에셋·크기·라이선스. [CSS 토큰](../../frontend/src/styles/tokens.css), PNG와 배치 소스 대조 |
| `docs/UI_UX_ARCHITECTURE.md` | [docs/architecture/UI_UX_ARCHITECTURE.md](../architecture/UI_UX_ARCHITECTURE.md) | R6-02 이동 · 현행 | 화면·역할 지시·검색 이력·반응형 흐름. [구현 경계와 API 계약](../architecture/UI_UX_ARCHITECTURE.md#5-구현-경계와-api-계약) 대조 |
| `docs/COMMIT_CONVENTION.md` | [docs/development/COMMIT_CONVENTION.md](COMMIT_CONVENTION.md) | R6-03 이동 · 현행 | Conventional Commits의 제목·본문·푸터와 `BREAKING CHANGE` 표기. 기존 타입·예시와 Git 권한 링크 대조 |
| `docs/UI_UX_VERIFICATION.md` | [docs/development/UI_UX_VERIFICATION.md](UI_UX_VERIFICATION.md) | R6-03 이동 · 현행 절차와 과거 기록 | 최초 검증 표·시나리오 보존. [최근 로컬 실행 기록](UI_UX_VERIFICATION.md#최근-로컬-실행-기록) 및 현행 CI·수동 검증 방법 |
| `.github/pull_request_template.md` | [PR 템플릿](../../.github/pull_request_template.md) | R5-03·R6-03 갱신 · 현행 | PR의 자동 검사·수동 검증·배포 체크리스트. [CI](../../.github/workflows/ci.yml)와 작업명 대조 |
| `backend/migrations/README` | [Alembic 안내](../../backend/migrations/README) | R6-04 갱신 · 현행 | 단일 SQLite DB·리비전 위치. [Alembic 설정](../../backend/alembic.ini)과 운영 문서 경로 대조 |
| `frontend/public/assets/LICENSE` | [에셋 라이선스](../../frontend/public/assets/LICENSE) | 유지 · 현행 | Pixel Agents·MetroCity·프로젝트 에셋의 출처와 고지. R6-02 디자인 시스템 참조 대조 |
| 신규 | [docs/adr/0001-module-boundaries-and-compatibility.md](../adr/0001-module-boundaries-and-compatibility.md) | R1-03 추가 · 승인된 결정 | 모듈 소유권, 의존 방향, 트랜잭션·호환·복귀 기준. §3.1 및 §4의 실제 배치와 연결 |
| 신규 | [docs/README.md](../README.md) | R6-04 추가 · 현행 색인 | 운영·개발·UI 문서 탐색, 현행 가이드와 확장 계획 구분. 루트·프런트 README와 상호 참조 |

이동 커밋은 운영 `04d0d94`, UI 설계·디자인 `ccd63c3`, 커밋 규칙·검증 기록 `4c58d9b`다. R6-04의 `4468eaa`에서 문서 색인과 README 탐색 경로를 정비했다. 개별 운영 절차와 UI·개발 검증 방법은 표에 연결된 소유 문서에서 갱신한다.

### 10.2 실행 규칙

- 목록에는 경로, 목적, 상태(현행/계획/폐기 후보/미검증), 코드 근거, 불일치, 처리 방식, 신규 경로, 검증 결과를 기록한다.
- 기존 문서의 유효한 설계 의도·운영 절차·주의사항을 보존한다. 실제 코드와 불일치하면 소스·설정·테스트 근거로 최신화하고 의도와 구현이 충돌하면 별도 이슈로 보고한다.
- UPPER_SNAKE_CASE.md와 lowercase 디렉터리를 적용한다. README.md, AGENTS.md, GitHub 규약 파일, 번호형 ADR은 예외다. 승인된 이동은 실제 파일에 적용하고 이전 경로의 참조를 모두 수정한다. git mv 대신 일반 파일 이동으로 staging을 방지한다.
- 중복 정보의 소유 문서를 지정하고 링크로 대체한다. 삭제·대규모 통합은 사용자 승인 및 보존 내용 매핑 후 수행한다. 문서 정비를 이유로 기존 기능을 변경하지 않는다.
- README는 소개 및 시작 안내 중심으로 유지하고 상세 설명은 하위 문서로 연결한다. 한국어 명사형 제목, 용어, 제목 계층, 코드 블록 언어를 통일한다.
- 실제 설치·배포·복구 명령은 코드와 설정을 대조하고 실행은 AGENTS.md 권한을 따른다. 미실행 명령을 검증 완료로 표시하지 않는다.
- SQLite WAL 및 기존 DB 스키마 유지. 백업은 WAL을 고려한 일관된 백업 방식으로 설명하고 복원은 테스트 DB에서 검증한다. 운영 데이터 변경 금지.

### 10.3 문서 인수 테스트 (D01~D08)

- [ ] D01 모든 기존 문서에 처리 결과 및 근거 기록, 유효 내용 누락 없음
- [ ] D02 승인된 이동·이름 변경 완료, 파일명 규칙 일치
- [ ] D03 README/문서 색인/상대 링크/앵커/이미지/CI 참조 유효
- [ ] D04 코드 경로·API·설정·명령·DB·Compose·UI 설명 실제 구현과 일치
- [ ] D05 구현 완료와 계획·미검증 구분, 중복 및 상충 설명 제거
- [ ] D06 AGENTS.md 및 COMMIT_CONVENTION.md의 주석·설치·Git 규칙 일치
- [ ] D07 기존 운영 지식 보존, 삭제·통합 승인 기록, 비밀정보 미노출
- [ ] D08 문서 변경표와 검증 결과 제출, R8 사용자 승인

R7에서는 §7의 적용 범위와 문서 인수 자료를 함께 확인한다. 설치가 필요한 테스트 및 Docker 빌드는 사용자에게 명령을 전달하고 결과 확인 전 통과 처리하지 않는다.

### 10.4 R6 검증 근거 및 인수 대기 항목

R6-05는 `4468eaa` 기준 경로와 이전 단계의 실행 기록을 정리한 문서 검토다. 통합 회귀 및 실제 환경 확인은 R7, D08 최종 인수는 R8에서 기록한다.

| 항목 | R6까지 확인한 근거 | 이후 확인 |
| --- | --- | --- |
| D01 문서 목록 | §10.1에서 기존 14개와 신규 2개의 처리·소유 문서·근거 연결 | R7-04에서 누락과 중복 재검토 |
| D02 이동·이름 | 이동 6건과 신규 2건을 Git 이력 및 실제 파일과 대조. README·라이선스·GitHub 템플릿의 기존 이름 유지 | R7-04에서 최종 경로 확인 |
| D03 참조 | 추적 Markdown 14개의 로컬 참조 378건(앵커 43건 포함), 디자인 PNG 63개와 README·PR 템플릿의 CI 참조 정적 확인 | R7-04에서 최종 참조 재검사 |
| D04 구현 정합성 | §3.1의 백엔드 이전 57개 파일과 §4의 프런트엔드·엔진 9개 변경 단위, Compose·설정·CI 명령·Alembic 경로 대조. R6-03의 백엔드 71개·프런트 로그 2개 및 린트·타입·빌드 결과는 [실행 기록](UI_UX_VERIFICATION.md#최근-로컬-실행-기록) 참조 | R7-01~02 로컬 회귀 및 R7-03 운영 배포·기능 확인 |
| D05 현행·계획 구분 | 색인에서 운영·개발 가이드와 확장 설계를 구분. 통합 워커와 API 공급자는 현행, Runner·Workspace·Preview는 미구현 확장 | R7-04에서 오래된 설명과 미검증 표시 재검토 |
| D06 개발 권한 | [AGENTS.md](../../AGENTS.md)와 [커밋 메시지 규칙](COMMIT_CONVENTION.md)의 역할, README·PR의 사용자 직접 설치·Git 절차 대조 | R7-04에서 전체 문서 예시 재검토 |
| D07 운영 지식 | [배포·롤백](../operations/DEPLOYMENT_GUIDE.md#업데이트와-데이터-유지) 및 [백업·시험 복원](../operations/BACKUP_AND_RECOVERY.md#복원-검증-범위)으로 운영 지식 연결. R6-01의 합성 WAL·체크섬 검증 기록, 승인된 이동 범위와 예제의 시크릿 참조 대조 | R7-03의 운영 배포 결과와 검수 제외 항목 기록, R7-04에서 보존·비밀정보 검토 |
| D08 사용자 인수 | 문서 변경표와 기준 커밋 확보 | R7-04 결과와 최종 SHA를 제출하고 R8 사용자 승인 기록 |
