# Pixel Agent Office — Multi-Runtime Architecture v1.4

작성일 2026-12-21 · 상태 미구현 확장 계획 · 현행 경로 대조 기준 `4468eaa`

## 0. 선행 조건 — 리팩터링

[리팩터링 계획](../development/REFACTORING_PLAN.md)의 R0~R8 완료 및 사용자 승인 이후 확장을 시작한다. R6에서 재사용 후보를 실제 경로에 대조했으며, 구현은 R8에서 승인한 최종 경로와 계약을 기준으로 한다. 신규 업무 모듈은 `backend/app/modules/` 아래에 두고 워커 실행 제어는 `backend/app/workers/`에 둔다. 경계 결정과 호환 근거는 [ADR 0001](../adr/0001-module-boundaries-and-compatibility.md)에서 확인한다.

## 1. 적용 범위 및 검증 수준

기존 설계의 Codex·Gemini 연동, 협업, Workspace, Live Preview 목표를 유지한다. R6-05에서 기존 파일 위치와 주요 선언·호출을 정적으로 대조했다. 신규 경로와 계약은 제안이며, 실행 가능성과 스키마 변경 범위는 R8 승인 이후 Phase 0에서 최종 HEAD를 기준으로 검증한다.

## 2. 현행 구조와 재사용 원칙

- React 19 / TS / Vite 8 / PixiJS 8, FastAPI / Python 3.13 / SQLAlchemy / Alembic / SQLite WAL.
- 15석: PM 1, Planner 2, Researcher 2, Developer 6, QA 2, Editor 2. 역할 단위 모델 설정을 우선 유지한다.
- Compose 서비스: migrate(일회성), api, worker, web. api와 worker는 동일 backend 이미지, UID/GID 1000 기본값, data 공유; worker의 config/secrets는 읽기 전용. web만 기존 외부 tunnel 네트워크 연결.
- [통합 워커](../../backend/app/workers/unified_worker.py)는 [레인 분배](../../backend/app/workers/unified_dispatch.py)의 `UnifiedTaskClaimer`와 [공용 실행 루프](../../backend/app/workers/worker_loop.py)의 `watch_parallel_tasks`를 사용한다. 리뷰·명령이 [공통 점유 트랜잭션](../../backend/app/workers/task_claim.py)을 공유하며, 기존 임대·병렬 제한·예약·재시도·PM DAG·SSE·GitHub App·A/B/C 권한을 재사용한다.
- 신규 Redis, Celery, 별도 오케스트레이터, 별도 메시지 브로커, PostgreSQL, Traefik 도입은 초기 범위에서 제외한다.

목표 구성에는 아래 그림의 Agent Runner, Workspace API, Preview Manager와 전용 게이트웨이가 포함된다.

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

| 현행 파일·경로 | 확장 계획 |
|---|---|
| [Compose](../../compose.yaml) | 기존 4개 서비스를 유지하며 Runner 전용 네트워크와 Workspace 볼륨을 검토. Preview는 후속 단계 |
| [통합 워커](../../backend/app/workers/unified_worker.py) | 기존 레인과 실행 위임 기반으로 `provider_has_key` 시작 검사를 Runtime 준비 상태까지 확장 |
| [명령 실행기](../../backend/app/modules/tasks/command_runner.py) · [결과 저장](../../backend/app/modules/tasks/command_outcome.py) | `execute_claimed_command_task`의 작업 분배 접점 검토. 기존 PM 계획·텍스트 생성 및 임대 확인 후 결과 저장 유지 |
| [모델 실행](../../backend/app/workers/model_execution.py) | `TaskModelRunner`의 폴백·모델 슬롯과 Runtime 실행을 연결할 위치를 Phase 0에서 결정 |
| [LLM 계약](../../backend/app/infrastructure/llm/llm.py) | `ChatMessage`와 `LLMProvider` 텍스트 생성 계약 유지. 파일을 변경하는 실행은 별도 계약에서 담당 |
| [API 공급자](../../backend/app/infrastructure/llm/llm_providers.py) | `complete_model_text`, `provider_has_key`, `require_provider_key` 등 API 전용 기능 유지. 신규 CLI 인증은 Runner 범위 |
| [공급자 모델 설정](../../backend/app/modules/providers/provider_settings.py) | `ModelReference`, `RoleModels`, `ProviderSettings`와 기존 YAML을 대조해 Runtime 프로필 연결 방식 결정 |
| [FastAPI 조립](../../backend/app/main.py) | 기존 라우터 조립 패턴에 Workspace·Preview 등록 |
| [역할 설정 예제](../../config/agents.example.yaml) | 15석 배치 및 `max_parallel_runs` 유지 |
| [모델 설정 UI](../../frontend/src/features/settings/model/) · [작업 UI](../../frontend/src/features/tasks/) | Runtime 설정·diff·Preview 연결에 사용할 컴포넌트를 Phase 0에서 확인 |
| [Nginx 설정](../../infra/nginx/default.conf) | 기존 `/api` 및 SSE 프록시를 유지하고 Preview 전용 origin 검토 |

## 4. 신규 모듈 제안

```text
backend/app/
  modules/runtimes/           # contracts, dispatcher, runner_client, readiness
  modules/workspaces/         # repo authorization, snapshot metadata, read router
  modules/previews/           # build request, lifecycle metadata, router
agent-server/         # internal service, adapters/codex, adapters/google
preview-manager/      # restricted build controller (later phase)
config/runtime-profiles.example.yaml
```

API와 worker는 DB 상태의 소유자이며 runner는 DB에 직접 쓰지 않는다. runner가 새 작업을 스케줄링하지 않는다. 내부 인증된 HTTP + 이벤트 스트림을 사용하고 worker가 기존 저장 및 SSE 경로로 전달한다. 내부 네트워크만으로 인증을 대체하지 않는다.

## 5. Runtime 계약과 설정

P2-01 [내부 런타임 계약](../../backend/app/modules/runtimes/contracts.py)은 `execute`, `cancel`, `status`, `readiness`, `events`를 정의한다. 요청은 작업·실행·시도 ID, 실행 프로필, 지시, 권한, 실행 마감 시각을 전달한다. 작업 공간을 읽는 프로필에는 `workspace_id`와 고정 `snapshot_sha`가 필요하다. 원본 Lease와 공급자 자격 증명은 실행 요청에 포함하지 않는다. 결과는 종료 상태, 요약 및 분류된 오류 코드로 구성한다.

```yaml
# config/runtime-profiles.yaml 계약 예시
profiles:
  codex-read:
    runtime: codex_cli
  antigravity-read:
    runtime: antigravity_cli
```

기본 `existing-api` 프로필은 런타임 YAML 없이 기존 `config/providers.yaml`의 역할별 주·예비 모델, 출력 한도와 모델 오버라이드를 읽는다. [프로젝트 정책](../../config/runtime-profiles.example.yaml)은 저장소 허용 목록의 `project_id`별로 허용 프로필과 기능별 자동 규칙을 정의한다. 직접 선택에서는 해당 프로필을 검증하고, 자동 선택에서는 요구 기능에 맞는 규칙 하나를 적용한다. 읽기 전용 실행에는 프로젝트 설정에 고정한 스냅샷을 전달한다.

[P2-02 실행 경계](../../backend/app/modules/tasks/runtime_execution.py)는 기존 큐의 지정한 독립 직접 명령을 원자적으로 점유한다. API는 설정한 주 모델의 키를 확인한 뒤 기존 명령 실행기·모델 한도를 재사용한다. CLI는 승인된 내부 실행기의 ChatGPT 또는 Google 로그인, 유료 계정, 추가 크레딧 사용 차단, 현재 확인한 포함량을 검증한다. 구독 실행 전체에 동시 1개 한도를 적용한다. 한도 소진이나 시간 초과 시 같은 시도의 종료를 요청하고 실패를 저장한다. 이전 포함량 확인값, 같은 작업의 재호출 및 만료된 CLI 작업의 기존 API 레인 자동 복구는 차단한다. [런타임 단건 검증과 내부 연결 계약](../../agent-server/README.md#런타임-선택과-구독-준비-상태-검증)

P2-03의 [런타임 조회 API](../../backend/app/modules/runtimes/runtime_router.py)는 로그인 후 `GET /api/runtime/profiles`로 프로필과 준비 상태를 제공한다. 명령 화면의 `role_id` 조회에는 GitHub 접근 권한을 확인한 프로젝트의 선택 규칙과 역할 API 키 설정 여부를 포함한다. 설정 화면의 CLI 상태는 내부 실행기가 보고한 구독 조건에서 확인한다.

직접 명령 등록의 선택적 `runtime` 필드에는 `mode`(`automatic` 또는 `manual`), `capability`(`text` 또는 `workspace_read`)를 담고, 직접 선택에는 `profile_id`를 함께 보낸다. 접수 시 프로젝트·프로필·스냅샷을 확정하고 [0022 마이그레이션](../../backend/migrations/versions/0022_add_runtime_command_choices.py)의 선택 테이블에 작업 등록과 함께 저장한다. 통합 워커는 기존 좌석·모델 한도를 적용하고 접수 이후 확정된 프로젝트나 프로필·스냅샷이 달라졌으면 실행을 중단한다. 실행을 확인하지 못한 만료 Lease는 기본 API 큐에서 제외한다. 중단 이후의 안전한 재처리는 별도 검증이 필요하다.

작업 상세의 `runtime`에는 선택 방식, 프로필, 진행 상태와 분류된 오류를 담는다. 구독 소진 응답에 갱신 시각이 있으면 `quota_reset_at`(Unix 초)을 저장한다. 작업 상세 화면은 기존 상태 SSE를 받은 뒤 최신 상세를 다시 조회한다. [작업 상세 UI](../../frontend/src/features/tasks/TaskRuntimeCard.tsx)

## 6. Docker 및 인증

P1-01은 [별도 Compose 프로젝트](../../agent-server/compose.yaml)로 샘플만 읽는 더미 Runner를 기동한다. 통신은 컨테이너 루프백의 인증된 `POST /internal/runs`로 제한한다. non-root, 읽기 전용 rootfs와 샘플 마운트, 제한된 임시 쓰기 공간, capability 제거와 자원 한도를 적용한다. 내부 인증 토큰 하나를 시크릿 파일로 연결한다. 실행 및 검증 명령은 [Agent Server PoC 안내](../../agent-server/README.md)를 따른다.

P1-02는 [별도 실행 구성](../../agent-server/compose.codex.yaml)에서 Codex `0.180.0`을 사용한다. 공식 CLI가 관리하는 전용 인증 홈과 샘플 마운트만 제공한다. 사용자가 추가 크레딧을 쓸 수 없는 구독 조건을 확인한 뒤, 어댑터가 ChatGPT 로그인 모드와 `poc-read` 권한 프로필을 검증한다. JSONL은 샘플 일치와 상태만 반환하고 취소·시간 초과는 Linux 프로세스 그룹에 적용한다. [실계정 검증 절차](../../agent-server/README.md#codex-cli-실계정-읽기-검증)

P1-03에서는 [통합 워커의 명시적 단건 모드](../../agent-server/README.md#통합-워커-샘플-검증)로 대기 중인 읽기 샘플 UUID 한 건을 점유하고 루프백 Agent Server로 호출한다. 작업 UUID와 Lease는 워커에서 보유하고, 응답을 기존 결과·이력 트랜잭션에 저장해 작업 상세와 SSE로 전달한다. 기본 레인과 공급자 모델 선택은 기존 흐름을 따른다. 실제 저장소·공급자 계정 연동은 이 샘플 경로에서 제외한다.

스냅샷 QA는 기존 Gemini API를 재사용한다. Antigravity CLI의 개인 유료 구독 인증은 독립 런타임의 검증 범위다. [Gemini 스냅샷 QA 계약](#71-gemini-스냅샷-qa-계약)

P3-03의 [Antigravity 읽기 PoC](../../agent-server/README.md#antigravity-cli-개인-구독-읽기-poc)는 공식 CLI `1.6.4`를 고정 테스트 환경에서 호출한다. 접수된 프로필의 모델과 추론 강도를 준비 상태 조회와 단일 읽기 실행에 전달한다. 워커는 접수 이후 해당 설정이 바뀌면 실행을 중단한다. 실행기는 고정 샘플의 해시·권한, 계정 및 포함량을 확인하고 취소 시 같은 프로세스 그룹을 정리한다.

런타임 설정은 `GET /api/runtime/antigravity/models`로 실행기가 확인한 모델과 강도를 조회하고, `PUT /api/runtime/profiles/{profile_id}/antigravity`로 Antigravity 프로필의 선택을 저장한다. 두 요청은 GitHub 세션을 확인하고, 저장에는 `X-Office-Action: runtime-antigravity-update` 헤더가 필요하다. 저장 전에 현재 조합을 다시 검증하고, 편집을 시작한 이후 해당 프로필의 선택이 바뀌면 `409`를 반환한다. [런타임 설정 API](../../backend/app/modules/runtimes/runtime_router.py)

P4-03의 실행기 설정은 `GET /api/runtime/runners`에서 공급자별 허용 실행기 ID와 등록·로그인 상태를 조회하고, `PUT /api/runtime/runners/{runtime}`에서 관리 세션과 `X-Office-Action: runtime-runner-update` 헤더를 확인한다. 요청 본문은 `runner_id`(해제는 `null`)와 조회 시점의 `expected` ID만 포함한다. 공급자 간 교차 등록을 막고, 새 CLI 작업은 접수한 실행기 ID가 변경되면 실행을 중단한다. 기존 단일 실행기 및 이미 저장된 작업의 형식은 계속 지원한다. [실행기 설정 API](../../backend/app/modules/runtimes/runner_settings_router.py) · [실행기 등록 절차](../../agent-server/README.md#공급자별-실행기-등록)

P4-04의 `POST /api/runtime/runners/codex/account`는 관리 세션과 `X-Office-Action: runtime-codex-account` 헤더, 요청의 실행기 ID가 현재 Codex 등록과 일치하는지 확인한다. 계정 상태·시작·취소·로그아웃을 인증된 루프백 실행기에 전달하고, 브라우저에 노출되는 공식 승인 URL은 로그인 시작 응답에만 포함한다. 고정 버전 App Server가 브라우저 동의와 전용 홈의 자격 증명을 관리한다. 공통 준비 상태는 P4-06 추가 크레딧 차단 확인 전까지 `credits_not_blocked`이며, 무과금 샘플 모드는 고정 입력의 로컬 읽기 및 취소만 검증한다. [Codex 계정 연결 및 검증](../../agent-server/README.md#codex-공식-chatgpt-계정-연결)

`GET /api/runtime/codex/models`는 등록된 실행기가 ChatGPT 로그인 상태에서 공식 `model/list`로 조회한 모델 ID와 모델별 지원 강도를 제공한다. `PUT /api/runtime/profiles/{profile_id}/codex`는 관리 세션·변경 헤더와 현재 계정 목록을 다시 확인하고 실행기 또는 편집 대상이 바뀌었으면 저장을 거절한다. 저장된 `codex.model_id`와 선택적 `codex.effort`는 프로필 설정과 표시에서 사용하며, Codex 실행이 차단된 동안 워커 실행 입력에 전달하지 않는다. [Codex 모델 설정](../../agent-server/README.md#codex-모델-및-추론-강도-설정)

P4-05의 `GET /api/runtime/runners/antigravity/account`는 관리 세션과 현재 등록 ID를 확인하고 기존 루프백 상태 계약으로 공식 CLI의 로그인 여부를 조회한다. 사용자는 전용 홈의 `agy login --no-browser` 또는 `agy logout`을 터미널에서 실행한다. 로그인 성공은 유료 플랜의 증명이 아니며, 기존 운영자 확인·크레딧·포함량 검사를 적용한다. 실행기가 인증 실패를 관측하면 이전 플랜 확인을 폐기한다. [Antigravity 계정 연결 및 변경](../../agent-server/README.md#오피스의-google-로그인-확인과-계정-변경)

P4-06의 프로필 조회는 `subscription`에서 실행기 연결·계정·개인 유료 플랜·추가 크레딧 차단·기본 포함량을 구분한다. 화면과 워커는 같은 준비 판정으로 최신 포함량과 비용 차단을 검증한다. 최근 실행의 소진 시각 이전 확인값은 갱신 시각이 지나도 실행 승인에 사용할 수 없다. Codex App Server는 공식 기본 한도를 조회하지만 자동 충전 차단을 확인할 수 없어 실제 실행을 계속 차단한다. [Codex 포함량 및 비용 차단](../../agent-server/README.md#추가-크레딧-차단-전-읽기-계약-검증)

## 7. GPT ↔ Gemini 협업

P4-01은 [PM 계획 등록·진행 경로](../../backend/app/modules/orchestration/plan_repository.py)에 승인된 스냅샷과 선행 단계 인계를 연결한다. `POST /api/tasks/commands`에서 `role_id: pm`, `routing_mode: orchestrated`, 접근 가능한 `project_id`, `runtime: {"mode":"automatic","capability":"text"}`로 요청한다. 명령 등록 헤더는 기존 `X-Office-Action: task-command-create`를 사용한다. 요청한 프로젝트에 읽기 스냅샷이 있어야 한다. 자동 런타임 PM 요청은 현재 API에서 사용하며 기존 웹 PM 명령은 기존 계획 경로를 사용한다.

PM은 기존 API 모델로 계획을 작성한다. 각 단계의 `capability`는 `text`(기본값) 또는 `workspace_read`다. 서버는 프로젝트의 `automatic` 규칙과 허용 목록으로 단계 프로필을 확정한다. 계획 모델은 프로필이나 스냅샷을 지정할 수 없다. 단계를 점유할 때 프로젝트·스냅샷·프로필이 여전히 일치하는지 검사한다. 실행은 기존 API 키 또는 구독 인증·비용·읽기 전용 검증을 거친다. [단계 런타임 점유](../../backend/app/modules/tasks/runtime_execution.py)

성공 단계의 산출물은 완료한 작업·실행·시도와 연결된 결과 텍스트(최대 12,000자)다. [내부 인계](../../backend/app/modules/orchestration/handoff_repository.py)는 `message_id`, 부모·출발·도착 작업 ID, 완료 실행·시도 ID, 프로젝트·스냅샷, 산출물 ID와 요약을 연결한다. 완료 상태·종료 이벤트·산출물·인계와 다음 단계의 대기열 전환은 동일 트랜잭션에 저장한다. 모든 직접 선행 작업의 완료와 인계를 확인한 뒤 다음 단계가 실행된다. DAG 간선마다 인계는 한 번 저장된다. API 단계는 인계 요약을 참고 자료로 받고, 구독 CLI 단계는 기존 읽기 전용 요청으로 동일한 스냅샷 참조를 받는다.

자동 런타임 PM 명령에 `snapshot_qa: true`를 지정하면 P4-02의 구조화된 검토가 활성화된다. PM 계획은 최종 산출물 단계 하나를 지정하고, 그 단계가 완료되면 부모 작업은 자료 승인을 기다린다. QA 판정은 작업 상세의 `snapshot_qa`에서 확인하며, 자료 전송은 API로 승인하고 최종 채택·재작업·거절은 작업 상세에서 결정할 수 있다. [PM QA 동작](../../backend/app/modules/orchestration/snapshot_qa_service.py) · [작업 상세 카드](../../frontend/src/features/tasks/TaskSnapshotQaCard.tsx)

### 7.1. Gemini 스냅샷 QA 계약

스냅샷 QA는 사용자가 출처를 확인하고 전송을 승인한 자료를 사용한다. 40자리 또는 64자리 소문자 16진수인 `snapshot_sha`는 PM 계획, 변경 자료, 테스트 보고서에서 일치해야 한다. 일반 단계 결과는 완료 시도의 산출물 참조로 검토와 연결된다. Gemini 입력의 변경 내용과 테스트 집계는 사용자가 승인한 자료에서 온다. [자료 계약](../../backend/app/modules/runtimes/qa_contracts.py) · [검토 호출](../../backend/app/modules/runtimes/gemini_qa.py)

| 자료 | 공급자에 전달하는 내용 |
| --- | --- |
| 스냅샷 | `snapshot_sha`와 제외된 변경 파일·테스트 검사 수 |
| 변경 내용 | 저장소 상대 경로로 만든 `diff:<경로>` 참조와 파일별 unified diff 헝크 |
| 테스트 보고서 | `test:<검사명>` 참조와 `passed`, `failed`, `skipped` 건수 |

QA 호출은 입력으로 받은 값만 사용한다. 로그 원문, 첨부 파일과 작업 경로 조회 권한은 호출 계약에 포함되지 않는다. 비밀 경로와 인식 가능한 자격 증명 형식이 포함된 자료는 항목 단위로 제외한다. 호출자는 전송 승인 전에 원문을 검토한다. 정규화 JSON이 64 KiB를 넘으면 전송을 중단한다.

`qa` 역할의 주 모델을 Gemini로 설정하면 각 승인 자료당 기존 Gemini API 키와 역할 출력 한도로 `generateContent`를 한 번 호출한다. JSON 응답의 `snapshot_sha`, `verdict`, `summary`, `findings`를 검증한다. 근거 참조는 실제 전송 자료에 포함돼야 한다. `pass`는 누락 없는 변경과 모두 성공한 테스트가 있고 문제 목록이 비었을 때 유효하다. `fail`은 근거 있는 문제를 요구한다. `insufficient_evidence`, 형식 오류, 공급자 실패는 재작업을 만들지 않고 종료한다. [Gemini 생성 API](https://aistudio.google.com/api-reference/generate-content)

1. 부모 작업이 `waiting_evidence`이면 `POST /api/tasks/{task_id}/snapshot-qa/evidence`에 `X-Office-Action: snapshot-qa-submit` 헤더를 사용한다. JSON의 `source_task_id`는 현재 작업 상세에 표시된 산출물 생산자이며, `confirm_send`는 `true`여야 한다. `evidence`에는 `snapshot_sha`, `diff: {snapshot_sha, files}`, `test_report: {snapshot_sha, checks}`를 담는다. `files`의 항목은 `path`와 `patch`, `checks`의 항목은 `name`, `passed`, `failed`, `skipped`다.
2. 검토가 통과하면 사용자 채택을 기다린다. 수정이 필요하면 사용자가 승인할 때만 같은 스냅샷에 대한 텍스트 수정 제안 단계가 생긴다. 재작업은 최대 2회이며, 다음 검토마다 해당 산출물의 새 자료 승인이 필요하다. 재작업은 기존 완료 노드를 참조하는 새 DAG 노드로 추가된다.
3. 작업 상세의 확인 대화상자 또는 `POST /api/tasks/{task_id}/snapshot-qa/decision`으로 결정한다. API는 `X-Office-Action: snapshot-qa-decide` 헤더와 현재 `review_task_id`, `decision: "approve"` 또는 `"reject"`를 받는다. 거절하거나 두 번째 재작업 이후 검토가 다시 실패하면 계획을 종료한다. 이전 검토 ID 또는 중복 요청은 `409`로 처리한다.

자료와 판정, 사용자 승인·거절은 검토별로 보존된다. 스냅샷 재검증과 기존 프로젝트 권한 검사를 사용하며, 이 단계에서 수행하는 재작업은 파일 수정 없이 제안을 작성한다. [QA 승인·검토 마이그레이션](../../backend/migrations/versions/0024_create_pm_snapshot_qa.py)

## 8. Workspace / Git

기존 config/repos.yaml 허용 목록과 GitHub App 설치 범위를 재사용하되 현재 PR 리뷰 권한과 clone/push 권한은 별개로 검증한다. read-only clone부터 시작. task별 Git worktree 또는 독립 clone, base SHA 기록, 동일 worktree 동시 쓰기 금지. worktree의 공용 .git 접근 위험을 고려해 강한 격리가 필요하면 독립 clone 사용. QA는 immutable snapshot을 검토한다. 개발 에이전트의 staging/commit/push/merge는 금지하며 사용자가 직접 수행한다. 서비스 내부 GitHub 기능은 기존 승인 계약과 별도 정책을 유지한다. 운영 checkout 직접 수정 금지.

### P5-01 프로젝트별 읽기 전용 checkout

초기 checkout은 GitHub의 고정 커밋 ZIP에서 작업별 파일 스냅샷을 생성한다. 프로젝트 운영자가 `config/repos.yaml`의 `workspace_checkout`을 활성화하고, 로그인 관리자의 설치·저장소 접근이 확인된 경우에만 생성할 수 있다. 프로젝트 직접 명령 또는 자동 PM 부모 작업에 고정한 40자리 커밋 SHA를 사용한다. 수집은 대상 저장소 한 곳의 별도 `contents: read` 설치 토큰으로 제한한다. GitHub 아카이브의 공식 리디렉션에는 설치 토큰을 전달하지 않는다. [운영 준비 및 검증](../operations/DEPLOYMENT_GUIDE.md#프로젝트-workspace-checkout)

`POST /api/projects/{project_id}/workspaces/{task_id}`는 `X-Office-Action: workspace-checkout`을 확인하고 봉인본을 생성한다. 같은 작업·커밋의 반복 요청은 기존 결과를 반환한다. 같은 경로의 `GET`은 소유권, 기준 커밋, 봉인본 SHA-256, 파일 수, 생성 시각만 제공한다. 저장은 `data/workspaces/<project_id>/<task_id>/sealed/`에 작업별로 분리하고 OS 파일 잠금으로 동일 작업의 생성과 임시 읽기 checkout을 직렬화한다. 봉인 ZIP에는 Git 메타데이터와 알려진 인증 경로를 제외하고 검증된 일반 파일만 넣는다. 임시 checkout은 별도 디렉터리로 만들고 사용 후 회수한다.

Workspace를 활성화한 프로젝트의 PM QA는 봉인 스냅샷의 작업·설치·커밋 및 SHA-256을 확인한 뒤 기존 승인 흐름을 적용한다. 사용자가 제출한 diff와 테스트 결과는 기존 P4-02 승인 자료로 유지된다. [스냅샷 저장소](../../backend/app/modules/workspaces/workspace_store.py) · [통합 테스트](../../backend/tests/test_workspace_checkout.py)

### P5-02 Runner 읽기 권한과 격리

고정 작업공간을 사용하는 A 모드는 유효한 승인이 없으면 `waiting_approval`로 전환해 작업 Lease와 좌석을 반환한다. 현재 저장소 접근 권한이 있는 세션이 기존 작업 상세에서 읽기를 승인하거나 거절한다. 요청은 별도 만료 시각 없이 대기한다. 승인된 권한은 결정 시점부터 1시간 동안 유효하고 작업·저장소·설치·프로필·스냅샷에 한정한다. 작업 점유 시 만료된 승인은 새 승인 요청으로 전환한다. 거절은 `blocked`로 기록한다. B·C 모드는 승인 대기 없이 같은 읽기 한도를 적용한다.

관리형 프로젝트의 봉인본은 `workspace-check` Runner에 연결한다. 이 Runner는 전용 토큰, 작업·스냅샷 범위, 시작 시 OS 읽기 전용 마운트와 네트워크 격리 조건을 확인하고 봉인 ZIP의 `workspace.txt` 하나만 읽는다. 현재 검증 단계에서는 쓰기 권한, 빌드, 원격 변경과 관리형 프로젝트에 대한 구독 CLI 실행을 차단한다. [검증 Runner](../../agent-server/workspace_server.py) · [운영·검증 절차](../../docs/operations/DEPLOYMENT_GUIDE.md#작업별-runner-승인-검증)

P7-01은 기존 인증과 프로젝트·작업 경로 아래 `snapshots`, `tree`, `file`, `diff` 읽기 API를 추가한다. 트리·파일·diff는 지정한 봉인 SHA-256을 확인한 파일 핸들에서 읽으며 ZIP을 풀지 않는다. 비교에는 같은 프로젝트·설치·작업공간의 승인된 두 봉인본이 필요하다. 현재 고정 커밋과 운영자가 `workspace_read_history`에 명시한 이전 커밋만 Explorer에서 읽을 수 있다. 이전 커밋 허용은 새 checkout이나 Runner 실행을 승인하지 않는다. [Workspace Explorer API](../operations/DEPLOYMENT_GUIDE.md#workspace-스냅샷-읽기-api)

P7-02는 작업 상세의 프로젝트 참조를 사용해 기존 모달에 읽기 전용 Explorer를 연결한다. 비교 기준은 사용자가 제출한 작업 ID의 승인된 스냅샷이며, 파일과 unified diff는 텍스트로 렌더링한다. P7-03은 작업별 SSE에서 봉인 SHA-256을 독립 커서로 사용하고 현재 봉인본의 게시 메타데이터만 공개한다. Explorer는 재연결에도 선택한 체크섬을 유지하며, 첨부 다운로드는 파일 보기의 권한과 크기·인코딩 제한을 재사용한다.

## 9. Preview / Artifact

Agent Runner와 빌드 실행을 분리한다. Preview Manager는 승인된 profile과 snapshot으로만 build/run/stop. AI나 API에 Docker socket 직접 노출 금지. 제한된 호스트 controller 또는 별도 rootless Docker 환경 검토. 빌드도 임의 코드 실행이므로 non-root, cap_drop, CPU/memory/PID/disk/time limits, 네트워크 제한, 운영 시크릿 미전달. preview container에는 runtime 인증 홈 및 운영 DB 접근 금지.

Preview profile: project_id, snapshot_sha, approved image/build recipe, build command, start command, port, healthcheck, timeout, resource limits, TTL. 초기 Vite/정적 웹 한 종류 지원. 실제 lockfile 기준 설치·빌드 절차를 확인한다. 개발 에이전트는 설치 명령을 사용자에게 안내하고 직접 실행하지 않는다. 운영 Preview의 자동 설치는 별도 사용자 승인 정책 확정 전 비활성화한다; 동적 앱은 후속. 빌드 성공과 healthcheck 성공을 구분한다. 결과는 snapshot과 image digest로 연결. 새 탭 preview 우선, iframe 후속. 기존 Nginx 유지하되 동적 preview gateway를 별도 origin으로 구성하고 Cloudflare Access 보호. 운영 앱 쿠키를 preview origin에 전달하지 않는다. wildcard DNS/TLS/Access 정책은 실제 환경에서 확인. 공개 URL 생성은 금지.

P8-01은 관리자가 현재 봉인 작업의 SHA-256과 `vite-static-v1`을 제출하면 프로젝트에 명시한 로컬 빌더 이미지 ID와 5분 만료 시각을 담은 승인 자료를 발급한다. 운영자가 해당 파일을 호스트 런처에 직접 전달한다. 호스트는 승인된 이미지 ID를 고정하고 네트워크 없는 단건 빌더에 봉인 디렉터리와 승인 파일만 읽기 전용으로 연결한다. 빌더는 Linux cgroup v2와 마운트·권한·자원 제약을 검사한 뒤 이미지에 준비된 Vite를 고정 설정으로 실행한다. 표준 출력에는 결과 코드와 산출물 체크섬·개수·용량만 남는다. [격리 정적 Preview 빌드](../operations/DEPLOYMENT_GUIDE.md#격리-정적-preview-빌드)

P8-02는 시작·중지·재빌드를 `preview_runs`에 기록한다. API는 컨트롤러에 전용 인증 채널로 작업을 반환하고, 컨트롤러는 재시작하면 동일 실행 ID의 컨테이너와 고정 이미지 ID를 대조한다. 빌드 체크섬과 내부 HTTP 응답을 분리해 기록한다. 활성 실행은 전역 한 개로 제한하며 중지·만료·실패 뒤 정리가 확인될 때까지 슬롯을 유지한다. [Preview 수명주기 운영](../operations/DEPLOYMENT_GUIDE.md#preview-수명주기-운영)

P8-03의 게이트웨이는 실행마다 HTTPS 호스트를 분리한다. API가 Preview 전용 Access JWT의 발급자·대상·관리자와 현재 프로젝트·스냅샷·이미지·실행 상태를 대조한다. 호스트가 고정 Docker 명령으로 컨테이너 내부 HTTP의 정적 응답만 중계한다. 오피스 쿠키와 Access 토큰은 컨테이너에 전달하지 않는다. [인증된 Preview 진입](../operations/DEPLOYMENT_GUIDE.md#인증된-preview-진입)

Artifact: diff, build log, test report, static dist, zip 등의 메타데이터와 checksum, size, snapshot SHA, retention. 다운로드 권한 검증, 로그 redaction, 경로 탈출 차단. SSE로 빌드 상태/로그 chunk 전달; xterm.js는 초기 read-only, interactive shell 제외. TTL 및 동시 preview 1~2개 제안, 실제 미니 PC 자원 확인 후 조정.

P9-01은 승인된 Workspace diff와 정규화된 Preview 리포트의 스냅샷·크기·체크섬·보관 기한을 `workspace_artifacts`에 기록하고 파일은 SQLite와 같은 데이터 볼륨에 보관한다. 조회·다운로드에서 현재 설치와 함께 기준 스냅샷의 접근권도 다시 확인한다. 다운로드 직전에 파일 크기와 SHA-256을 검증하며, 만료된 건은 다운로드를 차단한 뒤 통합 워커나 운영 명령이 파일과 메타데이터를 회수한다. [Workspace 산출물과 보관](../operations/DEPLOYMENT_GUIDE.md#workspace-산출물과-보관)

P9-02는 Preview 상태 전이와 같은 트랜잭션에서 `preview_console_events`에 허용된 진단 코드만 기록한다. 실행·스냅샷을 고정한 SSE에서 커서 이후의 기록을 배치로 재생하며 정적 빌드와 내부 HTTP 검사를 따로 표시한다. Explorer는 승인된 diff·Preview 리포트의 보관과 첨부 다운로드에 기존 Artifact API를 사용한다. [읽기 전용 Preview 콘솔](../operations/DEPLOYMENT_GUIDE.md#읽기-전용-preview-콘솔)

## 10. 데이터 및 상태

SQLite WAL, SQLAlchemy, Alembic을 유지한다. 대량 CLI/빌드 로그와 결과물은 파일시스템에 저장하고 DB에는 상태 및 메타데이터를 기록한다. PostgreSQL 전환은 측정된 쓰기 경합 또는 분산 운영 요구에 따른 별도 결정이다.

P2-01 [리비전 `0021`](../../backend/migrations/versions/0021_create_runtime_runs_and_events.py)은 `runtime_runs`와 `runtime_events`를 추가한다. 작업 하나에 논리 `run_id` 하나를 배정하고 새 Lease의 시도가 예약될 때 `attempt_id`와 시도 번호를 갱신한다. 같은 Lease에서 들어온 예약은 기존 시도를 반환한다. [저장소](../../backend/app/modules/runtimes/runtime_repository.py)는 활성 Lease와 현재 시도를 확인하고, 기존 실행의 다음 순번만 허용한다. 공개 작업 SSE의 커서는 기존 작업 이력 ID를 그대로 사용한다. 런타임 이벤트는 별도의 `(run_id, seq)` 커서로 이전 시도를 포함해 재생할 수 있다.

이벤트에는 종류·실행/시도 ID·정규화 오류 코드만 기록한다. 원본 Lease 대신 결합 값을 워커 DB에 저장하고 모델 원시 응답과 인증정보는 기록하지 않는다. 단건 샘플 워커는 작업 점유와 런타임 예약을 한 트랜잭션에서 확정하고, 종료 이벤트와 기존 작업 결과·SSE 이력도 같은 트랜잭션으로 반영한다. Agent Server와 기존 API 모델 실행은 워커 DB의 런타임 테이블에 직접 쓰지 않는다.

P6-01에서 통합 워커는 연결이 끊긴 경우 남은 실행 기한과 조회 예산(최대 2초) 안에서 Runner에 같은 작업·실행·시도의 상태를 요청한다. Runner가 같은 프로세스에 보관한 종료 결과는 현재 Lease에서만 확정하며, 기존 `progress` 이벤트와 종료 결과를 연속 순번에 같은 트랜잭션으로 기록한다. Runner 재시작으로 상태를 알 수 없거나 결과 확인에 실패하면 해당 작업은 실패하며 새 실행을 요청하지 않는다.

통합 워커가 만료된 시도를 발견하면 접수한 구독 Runner에 같은 시도의 상태를 조회하고 실행 중이면 취소를 요청한다. 만료된 결과는 폐기하고 런타임 `timed_out`, 작업 `failed`를 한 트랜잭션으로 확정한다. 기존 예약 리서치 복구·재시도와 작업 SSE 커서는 그대로 사용한다. [장애 시 런타임 복구](../operations/DEPLOYMENT_GUIDE.md#런타임-중단-및-임대-만료-복구)

P6-02에서 같은 공급자의 모든 구독 프로필은 기록된 한도 소진과 갱신 시각을 공유한다. 공급자가 알려 준 갱신 시각까지 해당 공급자의 추가 모델 실행을 차단한다. 이후에는 최근 소진보다 최신이고 갱신 시각 이후의 잔여량 응답, 유료 플랜, 추가 크레딧 차단을 다시 확인한다. 구독 실행 실패에 자동 재실행이나 API 폴백을 적용하지 않는다. 운영 상태 API는 기존 큐 집계에 공급자별 마지막 실행·한도 기록과 예약 리서치의 재시도 대기 현황을 추가한다. 감사 이벤트에는 내부 작업·실행 식별자, 정규화 코드와 시각만 전달한다. [운영 상태와 로그](../operations/DEPLOYMENT_GUIDE.md#런타임-한도와-감사-로그)

P4-01 [리비전 `0023`](../../backend/migrations/versions/0023_create_pm_handoffs.py)은 `pm_plan_snapshots`, `pm_step_artifacts`, `pm_task_handoffs`를 추가한다. 기존 계획과 작업 테이블은 그대로 사용한다. 실제 Workspace 생성·격리, Preview 및 파일 산출물 보관은 후속 단계에서 다룬다. 기존 A/B/C 모드는 정책 입력이며 실제 sandbox와 실행 전 승인 조건은 별도 검증한다.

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
- [x] 기존 Gemini API에 승인된 변경·테스트 자료의 구조화 QA 내부 호출 연결
- [ ] Antigravity CLI의 유료 개인 계정·공식 실행 조건 확인 및 읽기 PoC

### Phase 4 — 협업
- [x] 기존 PM DAG의 스냅샷·단계 인계, 구조화 QA와 재작업 상한을 읽기 전용 fixture로 검증
- 완료: GPT 개발 → Gemini QA → 수정 → 승인 흐름 검증.

### Phase 5 — 권한/격리
- [ ] 프로젝트 allowlist, task workspace, A/B/C mapping, 승인/거절, secret 분리
- 완료: 타 프로젝트 접근, 무단 push, 승인 우회 차단.

### Phase 6 — 운영
- [ ] lease 만료/runner 재시작 복구, 예약 작업 호환, 사용량 한도 처리, 감사 로그
- 완료: 중복 실행 및 stale result 방지.

### Phase 7 — Workspace
- [x] tree/file/diff API와 작업 상세의 읽기 전용 탐색기
- [x] 작업별 봉인 스냅샷 SSE 갱신 및 승인 파일 다운로드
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
- [통합 워커](../../backend/app/workers/unified_worker.py)
- [명령 실행기](../../backend/app/modules/tasks/command_runner.py)
- [LLM 계약](../../backend/app/infrastructure/llm/llm.py)
- [LLM 공급자](../../backend/app/infrastructure/llm/llm_providers.py)
- [공급자 설정](../../backend/app/modules/providers/provider_settings.py)
- https://github.com/kkukdev/Pixel-Agent-Office/blob/main/backend/app/main.py
- https://github.com/kkukdev/Pixel-Agent-Office/blob/main/config/agents.example.yaml
- https://developers.openai.com/codex/noninteractive
- https://developers.openai.com/codex/app-server

권장 착수: Refactoring Plan R8 승인 및 Phase 0 이후 Phase 1~2를 작은 PR로 구현. 실제 테스트 전에는 기존 provider 설정 및 task DB의 세부 변경을 확정하지 않는다. v1.1은 상세 예시 참고용으로 보존하되 충돌 시 본 문서의 현행 구조 및 재사용 원칙을 우선한다.

## 14. 리팩터링 이후 모듈 경계

기존 경계는 R6에서 확인한 배치다. 확장 열은 R8 인수 이후 검토할 책임을 가리킨다.

| 모듈 | 현행 책임 | 확장 계획 |
| --- | --- | --- |
| [`backend/app/modules/runtimes/`](../../backend/app/modules/runtimes/contracts.py) | P2-01 실행 계약·저장소 구현 | 프로필 해석, 내부 시도·이벤트 재생, 고정 샘플 루프백 호출. 일반 작업의 dispatch와 readiness 연동은 후속 단계 |
| `backend/app/modules/workspaces/` | P7-01 | 프로젝트 권한, 봉인 스냅샷 및 트리·텍스트·diff 조회 |
| `backend/app/modules/previews/` | P8-01~03 | 현재 봉인본 빌드 승인, 실행 상태, 전용 Access 인가 |
| [산출물](../../backend/app/modules/artifacts/) | P9-01 메타데이터·권한 기반 다운로드·만료 정리 | 콘솔과 산출물 화면에서 조회 |
| [PM 오케스트레이션](../../backend/app/modules/orchestration/) | DAG 계획 저장·진행·집계 | handoff |
| [공급자 설정](../../backend/app/modules/providers/) | API 모델 설정 | Runtime 프로필 참조 검토 |
| [워커](../../backend/app/workers/) | 점유·임대·레인 분배 및 실행 위임 | Runtime 준비 상태와 실행 분배 연결 |
| [LLM 인프라](../../backend/app/infrastructure/llm/) | API 어댑터 | 기존 API 실행 경로 재사용 |
| [agent-server/](../../agent-server/README.md) | P1-01~P1-03 구현 | 독립 테스트 서비스, 내부 인증, 고정 샘플 읽기, Codex CLI 어댑터 및 샘플 워커 연결 |
| `preview-manager/` | P8-01~03 | 호스트 런처·컨트롤러·게이트웨이, Linux 격리, 고정 Vite 빌드와 내부 HTTP 중계 |
| `frontend/src/features/` 하위 `workspace/`, `preview/` | P7-01~P8-03 Explorer와 Preview 실행·인증 진입 | 산출물 화면 연동 |
| `frontend/src/features/` 하위 `console/`, `artifacts/` | P9-02 | Preview 콘솔 및 산출물 보관·다운로드 |
| `frontend/src/features/settings/runtime/` | 미구현 | Runtime 설정 화면 |

신규 기능은 기존 모듈 공개 service/contract를 사용한다. Runner와 Preview Manager는 DB를 직접 읽거나 쓰지 않는다. 기존 SQLite 작업 큐와 lease가 작업 상태의 권위 있는 원천이다. Phase 1은 읽기 전용 PoC만 허용하며 쓰기 및 빌드는 Phase 5 격리 검증을 통과한 뒤 허용한다. R8 이후에도 실제 코드와 문서가 다르면 구현 전에 변경안을 제출한다.


## 15. 문서 정합성 및 개발 권한

이전·실제 경로와 보존 근거는 [문서 이동 및 소유권 변경표](../development/REFACTORING_PLAN.md#101-문서-이동-및-소유권-변경표)에서 관리한다. [R6 검증 근거](../development/REFACTORING_PLAN.md#104-r6-검증-근거-및-인수-대기-항목)를 R7의 통합 회귀·문서 검증과 R8 사용자 인수에 연결한다. 확장 단계의 구현 상태는 Phase별 실제 결과로 갱신한다.

각 Phase에서 기존 문서를 먼저 찾아 수정하고 실제 코드 경로, 설정, 명령, API, 운영 절차를 갱신한다. 파일명 및 링크는 선행 문서의 규칙을 따른다. 문서 삭제·대규모 통합은 사용자 승인 대상이다. Phase 10 인수 시 코드와 문서의 정합성, 현행/계획 구분, 링크, 사용자 설치 및 Git 권한 준수 여부를 추가 확인한다.

루트 AGENTS.md의 한국어 주석, 사용자 직접 설치 및 Git 변경 금지 규칙은 모든 개발 Phase에 적용한다. 설치가 필요한 명령은 실행 위치와 검증 명령을 포함해 사용자에게 전달한다. 작업 종료 시 코드·문서 변경 요약, 실제 검증 결과, 권장 커밋 메시지를 보고한다. 서비스 자체의 자동화 기능과 저장소를 수정하는 개발 에이전트 권한은 별개이며 신규 자동 설치·게시 정책은 명시적 승인 전 활성화하지 않는다.
