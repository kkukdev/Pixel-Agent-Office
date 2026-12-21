# Pixel Agent Office — Multi-Runtime Architecture v1.4

작성일: 2026-12-21 · 상태: 공개 main 소스 일부 검토 기반 설계 개정안

## 0. 선행 조건 — 리팩터링

Refactoring Plan v1.1의 R0~R8 완료 및 사용자 승인이 필수다. 본 문서는 신규 기능 확장만 담당한다. 아래 기존 파일 경로는 리팩터링 전 근거이며 구현 시 R8에서 확정된 경로를 사용한다. 신규 모듈은 backend/app/modules/ 아래에 배치하고 worker 실행 제어는 backend/app/workers/에 둔다. R8의 실제 구조가 본 문서 예시보다 우선한다.

## 1. 적용 범위 및 검증 수준

본 문서는 v1.1의 목표(Codex/Gemini, 협업, Workspace, Live Preview)를 유지하되 구현 경로를 현행 저장소에 맞게 교정한다. 저장소 변경이나 실행 테스트는 수행하지 않았다. main의 README, compose.yaml, agents.example.yaml, unified_worker.py 및 command_runner.py, llm.py, llm_providers.py, provider_settings.py, main.py의 주요 선언과 호출 지점을 확인했다. 단일 커밋으로 고정한 전수 감사는 아니므로 Phase 0에서 HEAD SHA를 기록하고 나머지 호출 경로 및 스키마를 확인한다. 아래 신규 경로와 계약은 제안이다.

## 2. 현행 구조와 재사용 원칙

- React 19 / TS / Vite 8 / PixiJS 8, FastAPI / Python 3.13 / SQLAlchemy / Alembic / SQLite WAL.
- 15석: PM 1, Planner 2, Researcher 2, Developer 6, QA 2, Editor 2. 역할 단위 모델 설정을 우선 유지한다.
- Compose 서비스: migrate(일회성), api, worker, web. api와 worker는 동일 backend 이미지, UID/GID 1000 기본값, data 공유; worker의 config/secrets는 읽기 전용. web만 기존 외부 tunnel 네트워크 연결.
- UnifiedTaskClaimer는 review/command 레인을 라운드로빈으로 점유하며 watch_parallel_tasks에 위임한다. 기존 임대, 병렬 제한, 예약, 재시도, PM DAG, SSE, GitHub App, A/B/C 권한을 재사용한다.
- 신규 Redis, Celery, 별도 오케스트레이터, 별도 메시지 브로커, PostgreSQL, Traefik 도입은 초기 범위에서 제외한다.

```mermaid
flowchart TD
  U[Browser] --> E[Cloudflare Access / Tunnel] --> W[web / Nginx]
  W --> A[api / FastAPI / SSE]
  A <--> D[(SQLite WAL)]
  D <--> K[worker / Unified Worker]
  K --> L[Existing LLM API providers]
  K --> R[New Agent Runner]
  R --> C[Codex CLI]
  R --> G[Google CLI if supported]
  R --> S[Isolated task workspace]
  A --> X[Workspace read API]
  X --> S
  K --> P[Preview Manager]
  P --> B[Isolated build / preview]
  B --> N[Authenticated preview gateway]
  U --> N
```

## 3. 실제 파일별 변경 계획

| 확인된 파일 | 변경 방향 |
|---|---|
| compose.yaml | 기존 4개 서비스 유지; runner 추가, 별도 network 및 workspace volume; preview는 후속 |
| backend/app/tasks/unified_worker.py | 기존 레인 및 실행 위임 유지; provider_has_key 기반 시작 검사를 runtime readiness로 일반화 |
| backend/app/tasks/command_runner.py | claim 및 outcome 저장 유지; execute_claimed_command_task에서 작업 종류에 따라 runtime dispatch; _generate_plan 및 일반 텍스트 생성 경로 보존 |
| backend/app/tasks/model_execution.py | TaskModelRunner 호출 존재 확인; 구현 전문 확인 후 fallback, 모델 슬롯, runtime 실행의 접점 결정 |
| backend/app/integrations/llm.py | ChatMessage, LLMProvider Protocol 유지; 파일 수정 실행을 텍스트 completion 계약에 억지로 넣지 않음 |
| backend/app/integrations/llm_providers.py | complete_model_text, provider_has_key, require_provider_key 등 기존 API 전용 기능 유지; CLI 인증과 분리 |
| backend/app/provider_settings.py | ModelReference, RoleModels, ProviderSettings 확장 또는 별도 runtime profile 참조; 기존 YAML 호환 |
| backend/app/main.py | 기존 router 등록 패턴에 Workspace/Preview router 추가 |
| config/agents.example.yaml | 15석과 max_parallel_runs 유지 |
| frontend/src/features/ | 기존 설정/작업 화면에 runtime, diff, preview 기능 추가 (실제 컴포넌트명 Phase 0 확인) |
| infra/nginx/ | 기존 /api 프록시 유지; SSE 및 preview 별도 origin 검토 |

## 4. 신규 모듈 제안

```text
backend/app/
  modules/runtimes/           # contracts, dispatcher, runner_client, readiness
  modules/workspaces/         # repo authorization, snapshot metadata, read router
  modules/previews/           # build request, lifecycle metadata, router
agent-runner/         # internal service, adapters/codex, adapters/google
preview-manager/      # restricted build controller (later phase)
config/runtime-profiles.example.yaml
```

API와 worker는 DB 상태의 소유자이며 runner는 DB에 직접 쓰지 않는다. runner가 새 작업을 스케줄링하지 않는다. 내부 인증된 HTTP + 이벤트 스트림을 사용하고 worker가 기존 저장 및 SSE 경로로 전달한다. 내부 네트워크만으로 인증을 대체하지 않는다.

## 5. Runtime 계약과 설정

텍스트 생성과 코드 실행은 서로 다른 capability다. 기존 LLMProvider는 그대로 유지하고 신규 AgentRuntime은 execute, cancel, status, readiness, events를 제공한다. 요청: run_id, task_id, attempt_id, lease generation, runtime profile, workspace_id, snapshot SHA, prompt, permission profile, deadline. 결과: status, summary, session_id, changed paths, exit code, usage(optional), artifact refs. 이벤트: seq, run_id, type, sanitized payload. 재연결 시 seq 이후 재생, 중복 제거. lease 만료 후 기존 runner를 취소/격리하고 새 attempt만 결과를 확정한다. 비정상 종료 시 무조건 재실행하지 말고 status를 조회한다.

```yaml
# 신규 자체 설정 예시 (공식 공급자 설정 아님)
profiles:
  codex-dev:
    runtime: codex_cli
    auth: chatgpt
    capability: workspace_write
    reasoning_effort: medium
  gemini-qa:
    runtime: existing_api
    provider: gemini
    capability: text
```

기존 primary/fallback 설정을 마이그레이션 없이 읽을 수 있도록 기본값은 API. 모델 카탈로그/키 검증 UI는 API와 CLI 로그인 상태를 구분. CLI에 API 키가 없다는 이유로 실행 불가 판정하지 않는다. 기존 max_tokens는 CLI에서 지원 여부를 확인하고 미지원이면 숨긴다. CLI 한도 도달 시 유료 API 자동 전환 금지(명시적 정책이 있는 경우만 허용). 동시 CLI 1~2개는 추가 상한으로 제안하며 기존 전역/역할/모델 제한과 함께 적용한다.

## 6. Docker 및 인증

기존 compose.yaml에 추가하는 개념적 fragment (runner 이미지와 서버 구현 필요):

```yaml
services:
  worker:
    # 기존 설정 유지, runner 전용 환경변수와 network 추가
    environment:
      AGENT_RUNNER_URL: http://agent-runner:8080
    networks: [default, runner-net]
  agent-runner:
    build: ./agent-runner
    user: "${OFFICE_UID:-1000}:${OFFICE_GID:-1000}"
    init: true
    volumes:
      - ./workspaces:/workspaces
      - codex-home:/home/agent/.codex
    networks: [runner-net]
    restart: unless-stopped
volumes:
  codex-home:
networks:
  runner-net: {}
```

기존 worker environment의 GITHUB_APP_ID를 덮어쓰지 말고 병합한다. workspace 디렉터리 사전 생성 및 UID/GID 확인. runner-net은 공급자 통신을 위한 egress가 필요하다. 호스트 포트 미공개. 별도 내부 인증 시크릿을 최소 범위로 제공. runner에 기존 data/config/secrets 전체를 마운트하지 않는다. 인증 홈은 별도 보호하고 백업/로그에서 제외한다. 위 단일 runner는 PoC용이며 강한 격리는 작업별 컨테이너와 프로젝트별 mount가 필요하다.

Codex: 공식 CLI 설치 버전 고정, device login 지원 확인, codex login status, codex exec --json --sandbox read-only --cd /workspaces/... 로 읽기 PoC. 이후 workspace-write, JSONL parsing, process group cancel, timeout, App Server 기반 승인/세션을 검증한다. 구독 사용량은 공유되며 무제한 아님. 계정 자격과 공식 자동화 허용 범위 확인. API 키를 우발적으로 상속하지 않도록 환경변수 allowlist 사용.

Gemini: 현행 Gemini API를 우선 재사용한다. Gemini CLI 또는 Antigravity headless/구독 인증은 현재 계정과 공식 지원 여부를 검증한 뒤 별도 adapter로 추가한다. CLI 지원이 확인되지 않으면 API 경로 유지. Gemini API가 파일을 직접 읽는다고 가정하지 말고 승인된 diff/snapshot 자료를 전달한다. 이전 v1.1의 공급자 전환 정책은 이번 소스 검토에서 재검증하지 않았다.

## 7. GPT ↔ Gemini 협업

기존 PM DAG와 plan_repository의 attach_task_plan / advance_task_plan 호출 지점을 활용한다. 별도 A2A/MCP는 MVP 필수 아님. PM 계획의 하위 작업에 runtime profile, input artifact IDs, expected output schema, snapshot SHA를 연결한다. 작업 A 결과를 DB에 저장하고 의존 작업 B에 필요한 부분만 전달한다. 예: Gemini Planner(API) → Codex Developer(CLI) → Gemini QA(API, diff + test report) → Codex 수정 → 사용자 승인. 수정 반복은 기본 최대 2회 제안; DAG 자체는 순환 금지, 재작업은 새로운 단계로 추가. 서로의 CLI나 인증정보를 직접 호출/공유하지 않는다.

메시지 계약 제안: message_id, parent_task_id, from_task_id, to_task_id, kind(handoff/review/rework), snapshot_sha, artifact_ids, summary, schema_version. DB 트랜잭션으로 완료 상태와 전달 레코드를 기록하고 중복 방지. 공급자 출력은 신뢰하지 않는 데이터로 처리하며 권한 변경이나 추가 비용 승인은 백엔드 정책으로 결정한다.

## 8. Workspace / Git

기존 config/repos.yaml 허용 목록과 GitHub App 설치 범위를 재사용하되 현재 PR 리뷰 권한과 clone/push 권한은 별개로 검증한다. read-only clone부터 시작. task별 Git worktree 또는 독립 clone, base SHA 기록, 동일 worktree 동시 쓰기 금지. worktree의 공용 .git 접근 위험을 고려해 강한 격리가 필요하면 독립 clone 사용. QA는 immutable snapshot을 검토한다. 개발 에이전트의 staging/commit/push/merge는 금지하며 사용자가 직접 수행한다. 서비스 내부 GitHub 기능은 기존 승인 계약과 별도 정책을 유지한다. 운영 checkout 직접 수정 금지.

Workspace API 제안: GET /api/workspaces/{id}/tree, /file?path=..., /diff, /snapshots. 기존 인증 dependency 재사용. workspace ID로 서버 측 경로 매핑, 경로 탈출/심볼릭 링크/비밀 파일/대용량 제한. API는 read-only snapshot mount 또는 runner의 제한된 읽기 API 사용. 초기 Monaco read-only + diff, 이후 편집은 optimistic version check 및 승인. SSE에는 파일 본문 대신 변경 메타데이터 전달.

## 9. Preview / Artifact

Agent Runner와 빌드 실행을 분리한다. Preview Manager는 승인된 profile과 snapshot으로만 build/run/stop. AI나 API에 Docker socket 직접 노출 금지. 제한된 호스트 controller 또는 별도 rootless Docker 환경 검토. 빌드도 임의 코드 실행이므로 non-root, cap_drop, CPU/memory/PID/disk/time limits, 네트워크 제한, 운영 시크릿 미전달. preview container에는 runtime 인증 홈 및 운영 DB 접근 금지.

Preview profile: project_id, snapshot_sha, approved image/build recipe, build command, start command, port, healthcheck, timeout, resource limits, TTL. 초기 Vite/정적 웹 한 종류 지원. 실제 lockfile 기준 설치·빌드 절차를 확인한다. 개발 에이전트는 설치 명령을 사용자에게 안내하고 직접 실행하지 않는다. 운영 Preview의 자동 설치는 별도 사용자 승인 정책 확정 전 비활성화한다; 동적 앱은 후속. 빌드 성공과 healthcheck 성공을 구분한다. 결과는 snapshot과 image digest로 연결. 새 탭 preview 우선, iframe 후속. 기존 Nginx 유지하되 동적 preview gateway를 별도 origin으로 구성하고 Cloudflare Access 보호. 운영 앱 쿠키를 preview origin에 전달하지 않는다. wildcard DNS/TLS/Access 정책은 실제 환경에서 확인. 공개 URL 생성은 금지.

Artifact: diff, build log, test report, static dist, zip 등의 메타데이터와 checksum, size, snapshot SHA, retention. 다운로드 권한 검증, 로그 redaction, 경로 탈출 차단. SSE로 빌드 상태/로그 chunk 전달; xterm.js는 초기 read-only, interactive shell 제외. TTL 및 동시 preview 1~2개 제안, 실제 미니 PC 자원 확인 후 조정.

## 10. 데이터 및 상태

SQLite WAL, SQLAlchemy, Alembic을 유지한다. 대량 CLI/빌드 로그와 결과물은 파일시스템에 저장하고 DB에는 상태 및 메타데이터를 기록한다. PostgreSQL 전환은 측정된 쓰기 경합 또는 분산 운영 요구에 따른 별도 결정이다.

기존 task/lease/plan 스키마 전문 확인 후 Alembic으로 additive migration. 신규 후보: runtime_runs, runtime_events, workspace_snapshots, task_handoffs, preview_runs, artifacts. 실제 기존 테이블과 중복되면 재사용. SQLite 단일 쓰기 경합을 줄이기 위해 이벤트 batch, 짧은 transaction, bounded retention. runner는 직접 DB 접근 금지. 기존 task 상태와 세부 runtime 상태를 분리해 기존 SSE 소비자 호환. 기존 A/B/C 모드는 정책 입력이며 실제 sandbox/approval 강제와 동일하지 않다. 비대화형 CLI에서 중간 승인 지원 불가 시 실행 전 승인 또는 App Server로 전환; worker slot 장기 점유 방지 설계 필요.

## 11. 단계별 체크리스트 및 완료 기준

### Phase 0 — 리팩터링 완료 후 현행 정합성
- [ ] R8 승인 및 최종 HEAD SHA, 코드·문서 이동표, 회귀 테스트 및 D01~D08 결과 확인
- [ ] 실제 최종 문서 경로 및 현행/계획 구분 확인, 불일치 해소
- [ ] HEAD SHA 고정, command_runner/review_runner/model_execution/plan_repository/lease 및 router 전문 분석
- [ ] DB 모델, migration, provider 설정 UI, SSE event 계약, GitHub App 권한 확인
- [ ] 기존 테스트 baseline 및 Compose health 확인
- 완료: 실제 변경 파일과 회귀 기준 확정.

### Phase 1 — Runner PoC
- [ ] 별도 컨테이너, 공식 인증, read-only repo, JSONL, timeout/cancel
- [ ] 기존 worker에서 단일 테스트 작업 실행
- 완료: API 키 없이 지원되는 계정으로 실행하고 기존 작업 상태에 결과 반영.

### Phase 2 — Runtime dispatch
- [ ] 기존 API 경로 유지, profile/readiness/capability, fallback 비용 정책
- [ ] 기존 모델/역할/전역 제한 및 lease 연동, idempotency
- 완료: 기존 4개 API 공급자 회귀 테스트 통과 및 CLI 선택 가능.

### Phase 3 — Gemini
- [ ] 현행 Gemini API 재사용, CLI/Antigravity 공식 지원 확인 후 선택적 PoC
- 완료: API 기반 Gemini QA 가능; CLI 미지원이면 명시적으로 비활성화.

### Phase 4 — 협업
- [ ] 기존 PM DAG에 handoff 및 snapshot ref 추가, 구조화 QA, 재작업 상한
- 완료: GPT 개발 → Gemini QA → 수정 → 승인 흐름 검증.

### Phase 5 — 권한/격리
- [ ] 프로젝트 allowlist, task workspace, A/B/C mapping, 승인/거절, secret 분리
- 완료: 타 프로젝트 접근, 무단 push, 승인 우회 차단.

### Phase 6 — 운영
- [ ] lease 만료/runner 재시작 복구, 예약 작업 호환, 사용량 한도 처리, 감사 로그
- 완료: 중복 실행 및 stale result 방지.

### Phase 7 — Workspace
- [ ] tree/file/diff API, Monaco, SSE 갱신, snapshot 다운로드
- 완료: 사용자 브라우저에서 변경 전후 코드 확인.

### Phase 8 — Preview
- [ ] 격리 build, healthcheck, 인증 URL, start/stop/rebuild, TTL
- 완료: 동일 snapshot의 실제 웹 결과 확인, 운영 환경 영향 없음.

### Phase 9 — Console/Artifact
- [ ] read-only log, test report, artifact download, checksum, retention
- 완료: 빌드 실패 원인 및 산출물 확인 가능.

### Phase 10 — 보안 및 인수
- [ ] 자원 제한, secret redaction, 경로 탈출, preview origin, 재시작/정리 테스트
- 완료: 아래 인수 기준 모두 통과.

## 12. 인수 테스트

1. 기존 API 작업 및 PR 리뷰 정상. 2. 기존 PM DAG 정상. 3. 예약 리서치 정상. 4. 15석 상태 SSE 정상. 5. CLI 로그인 유지. 6. CLI 미인증 명확한 오류. 7. CLI read-only 차단. 8. workspace-write 범위 제한. 9. timeout/cancel 프로세스 종료. 10. lease 만료 stale 결과 차단. 11. 재시작 중복 실행 방지. 12. 사용량 소진 시 무단 API 비용 없음. 13. GPT/Gemini snapshot 일치. 14. QA 재작업 상한. 15. 승인 거절 반영. 16. 타 프로젝트 접근 차단. 17. 파일 경로 탈출 차단. 18. diff 정확성. 19. 빌드 실패 표시. 20. healthcheck 실패 표시. 21. preview 인증/쿠키 격리. 22. artifact checksum 및 권한. 23. 로그 시크릿 비노출. 24. TTL/자원 제한 및 운영 서비스 정상.

## 13. 출처 및 다음 작업

- https://github.com/kkukdev/Pixel-Agent-Office
- https://github.com/kkukdev/Pixel-Agent-Office/blob/main/compose.yaml
- https://github.com/kkukdev/Pixel-Agent-Office/blob/main/backend/app/tasks/unified_worker.py
- https://github.com/kkukdev/Pixel-Agent-Office/blob/main/backend/app/tasks/command_runner.py
- https://github.com/kkukdev/Pixel-Agent-Office/blob/main/backend/app/integrations/llm.py
- https://github.com/kkukdev/Pixel-Agent-Office/blob/main/backend/app/integrations/llm_providers.py
- https://github.com/kkukdev/Pixel-Agent-Office/blob/main/backend/app/provider_settings.py
- https://github.com/kkukdev/Pixel-Agent-Office/blob/main/backend/app/main.py
- https://github.com/kkukdev/Pixel-Agent-Office/blob/main/config/agents.example.yaml
- https://developers.openai.com/codex/noninteractive
- https://developers.openai.com/codex/app-server

권장 착수: Refactoring Plan R8 승인 및 Phase 0 이후 Phase 1~2를 작은 PR로 구현. 실제 테스트 전에는 기존 provider 설정 및 task DB의 세부 변경을 확정하지 않는다. v1.1은 상세 예시 참고용으로 보존하되 충돌 시 본 문서의 현행 구조 및 재사용 원칙을 우선한다.

## 14. 리팩터링 이후 모듈 경계

| 모듈 | 책임 |
|---|---|
| modules/runtimes/ | 실행 계약, profile, readiness, runner client |
| modules/workspaces/ | 프로젝트 권한, snapshot, tree/file/diff |
| modules/previews/ | 빌드 요청 및 실행 상태 |
| modules/artifacts/ | 산출물 메타데이터 및 다운로드 |
| modules/orchestration/ | 기존 DAG와 handoff |
| modules/providers/ | API 모델 설정 및 runtime profile 참조 |
| workers/ | 기존 claim/lease/dispatch 및 결과 반영 |
| infrastructure/llm/ | 기존 API adapter |
| agent-runner/ | 별도 서비스, CLI adapter 및 실행 격리 |
| preview-manager/ | 별도 제한된 빌드/실행 controller |
| frontend/src/features/workspace/, preview/, console/, artifacts/ | 신규 화면 및 기능 |
| frontend/src/features/settings/runtime/ | Runtime 설정 |

신규 기능은 기존 모듈 공개 service/contract를 사용한다. Runner와 Preview Manager는 DB를 직접 읽거나 쓰지 않는다. 기존 SQLite 작업 큐와 lease가 작업 상태의 권위 있는 원천이다. Phase 1은 읽기 전용 PoC만 허용하며 쓰기 및 빌드는 Phase 5 격리 검증을 통과한 뒤 허용한다. R8 이후에도 실제 코드와 문서가 다르면 구현 전에 변경안을 제출한다.


## 15. 문서 정합성 및 개발 권한

선행 문서는 `../development/REFACTORING_PLAN.md` v1.1이며 R0~R8 및 D01~D08 완료가 필수다. R6에서 기존 문서를 실제 코드 기준으로 정비하고 R7에서 회귀·문서 정합성을 검증하며 R8에서 사용자 승인한다. 본 설계는 신규 기능의 목표이며 구현 완료로 표시하지 않는다.

각 Phase에서 기존 문서를 먼저 찾아 수정하고 실제 코드 경로, 설정, 명령, API, 운영 절차를 갱신한다. 파일명 및 링크는 선행 문서의 규칙을 따른다. 문서 삭제·대규모 통합은 사용자 승인 대상이다. Phase 10 인수 시 코드와 문서의 정합성, 현행/계획 구분, 링크, 사용자 설치 및 Git 권한 준수 여부를 추가 확인한다.

루트 AGENTS.md의 한국어 주석, 사용자 직접 설치 및 Git 변경 금지 규칙은 모든 개발 Phase에 적용한다. 설치가 필요한 명령은 실행 위치와 검증 명령을 포함해 사용자에게 전달한다. 작업 종료 시 코드·문서 변경 요약, 실제 검증 결과, 권장 커밋 메시지를 보고한다. 서비스 자체의 자동화 기능과 저장소를 수정하는 개발 에이전트 권한은 별개이며 신규 자동 설치·게시 정책은 명시적 승인 전 활성화하지 않는다.
