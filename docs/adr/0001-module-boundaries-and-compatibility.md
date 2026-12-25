# ADR 0001 — 모듈 책임과 호환 이전

- 상태 · R1 결정 승인, R2~R5 이전 결과 확인
- 결정 범위 · R1-01 모듈 소유권·이전 순서·호환 전략, R1-02 ADR 경로·문서 보존 범위
- 이전 전 기준선 · `0d8602d8b112c15ade634eec8994536d02af7694`
- 실제 배치 확인 · `4468eaa` 기준 [백엔드 이동 매핑](../development/REFACTORING_PLAN.md#31-이동-매핑)과 [프런트엔드·엔진 이동 매핑](../development/REFACTORING_PLAN.md#4-프론트엔드-목표-구조)

## 배경

R0 기준 FastAPI 앱은 [`backend/app/main.py`](../../backend/app/main.py)에서 라우터를 조립했고, `backend/app/tasks/`에 작업 조회·저장, 리뷰, PM 계획, 예약, 권한과 워커 제어가 함께 있었다. 명령과 리뷰는 검색 파이프라인과 임대 조건을 공유했고, 리뷰 접수와 웹훅 전달 이력은 같은 트랜잭션에 기록됐다. 이 공유 관계와 트랜잭션 소유권을 기준으로 도메인 경계를 결정했다.

[Compose](../../compose.yaml)는 `migrate`, `api`, `worker`, `web` 네 서비스를 사용한다. SQLite WAL, SQLAlchemy, Alembic, 기존 REST·SSE, YAML, CLI, UI/UX와 배포 계약을 유지한다. Multi-Runtime은 [확장 설계의 선행 조건](../architecture/MULTI_RUNTIME_ARCHITECTURE.md)에 따라 R8 인수 이후 적용한다.

## 검토한 대안

| 대안 | 판단 근거 |
| --- | --- |
| 기존 `tasks/`·`integrations/` 안에서만 정리 | import 이동과 호출자 수정이 적지만, 검색·권한·예약·리뷰가 어떤 계약을 통해 서로 호출해야 하는지 디렉터리에서 드러나지 않는다. |
| 도메인별 서비스와 작업 큐로 분리 | 독립 배포가 가능하지만, 단일 SQLite 트랜잭션으로 기록하는 작업·이력·임대를 다시 설계해야 한다. 네 서비스의 기존 실행 계약과 운영 범위도 달라진다. |
| FastAPI 모듈러 모놀리스 안에서 단계별 이전 | 작업 큐와 트랜잭션을 유지하면서 각 도메인에 공개 호출 경계를 둘 수 있다. 이동과 로직 추출을 각각 검증할 수 있어 이 안을 선택했다. |

## 결정

### 백엔드 모듈 경계

라우터가 HTTP 요청·응답과 인증 위임을 담당하고, 서비스가 유스케이스와 트랜잭션을 조합하며, 저장소와 어댑터는 각각 영속성과 외부 연동을 담당한다. 모듈 간 호출은 공개 서비스와 계약을 사용한다. 쓰기 작업에 이미 열린 `Connection`이 필요한 경우 같은 연결을 전달한다. `core/`에는 DB 엔진·경로·운영 로그 같은 기반만 둔다. `shared/`에는 실제로 여러 도메인이 사용하는 순수 타입과 함수를 둔다.

아래 백엔드 경로는 `backend/app/` 기준이다. 이전 경로는 R0 기준선의 호출 관계를 기록한다.

| 이전 호출 경로 | 승인된 모듈 경계 | 유지할 계약 |
| --- | --- | --- |
| `search_settings.py`, `search_settings_router.py`, `tasks/web_search_pipeline.py`, `integrations/web_search.py` | `modules/research/`는 설정·검색 정책·파이프라인을 소유하고, `infrastructure/search/`는 Tavily·Brave 요청과 응답 가공을 소유한다. | 명령·리뷰는 공개 검색 서비스로 실행하고 DTO는 순수 타입만 참조한다. 기존 `settings=None` 호출은 호환 진입점에서 같은 기본값을 사용한다. |
| `integrations/provider_secrets.py` | LLM과 검색이 함께 쓰는 키 파일 어댑터를 `infrastructure/llm/provider_secrets.py` 한 곳에 둔다. | `secrets/providers.env`의 경로, 파일 우선 조회, 환경변수 폴백, 삭제 시 빈 항목 및 공유 잠금을 보존한다. |
| `tasks/permission_repository.py`, `tasks/tool_permissions.py`, `tasks/change_request_repository.py` | `modules/permissions/`가 도구 권한과 요구사항 변경안 결정을 소유한다. 결정 이후 PM 계획은 `modules/orchestration/`이 소유한다. | 변경안 상태, 작업·임대 상태 및 이력은 같은 트랜잭션에서 기록한다. 거절 후 중단을 선택하는 경우 기존 임시 권한 만료 조건을 유지한다. |
| `integrations/github_webhook.py`, `tasks/github_webhook_repository.py`, `tasks/external_execution_repository.py`, `tasks/review_publication_repository.py` | `modules/reviews/`가 웹훅 접수, 전달 이력, 리뷰 게시 예약·결과를 소유한다. `modules/projects/`는 허용 저장소를, `infrastructure/github/`는 App 인증과 PR 조회·전송을 소유한다. | 접수 기록, delivery/PR head·정책 버전 중복 확인, 리뷰 등록을 한 트랜잭션에서 수행한다. 게시 HTTP 호출은 DB 쓰기 트랜잭션 바깥에서 수행하고 기존 예약·확정·복구 흐름을 보존한다. |
| `tasks/tasks_router.py`, `tasks/task_history.py`, `tasks/plan_repository.py`, `tasks/research_schedule_repository.py`, `tasks/research_retry_repository.py` | 작업 조회·이력은 `modules/tasks/`, PM 계획은 `modules/orchestration/`, 예약·한도·예약 회차 재시도는 `modules/scheduling/`이 소유한다. | `record_task_status_change(connection, ...)`를 사용해 같은 연결에 이력을 기록한다. PM 계획 저장·후속 진행, 리서치 재시도 및 일반 결과 저장의 기존 연결 범위를 유지한다. |
| `tasks/unified_worker.py`, `tasks/worker_loop.py`, `tasks/task_leases.py`, `tasks/model_execution.py` | `workers/`가 레인 분배·실행 제어·Lease를 소유한다. 모델 설정은 `modules/providers/`에 둔다. | 각 레인은 공통 claim 조건과 같은 슬롯·좌석 한도를 사용한다. Lease 저장 모듈과 런처를 분리해 실행 경계의 역참조를 방지한다. |
| `agent_settings.py`, `office_router.py`, `operations_router.py` | `modules/agents/`는 역할·좌석 설정, `modules/office/`는 오피스 HTTP·SSE 조합, `modules/operations/`는 운영 큐 조회를 소유한다. | 오피스가 작업 조회 계약을 통해 SSE를 제공한다. 기존 15석·상태 필드와 이벤트 순서를 유지한다. |

[`backend/migrations/env.py`](../../backend/migrations/env.py)의 `target_metadata = None`과 Alembic head `0020`을 기준으로 확인한다. 모듈 이전 단계에서 ORM 메타데이터 연결이나 스키마를 새로 도입할 필요는 없다.

### 프론트엔드와 엔진 경계

`frontend/src/app/`은 화면 조합과 내비게이션을, `features/`는 업무 화면과 API·상태 갱신을 소유한다. 공통 HTTP 처리는 [`shared/api/apiClient.ts`](../../frontend/src/shared/api/apiClient.ts)에 둔다. 오피스 기능의 연결 계층이 상태와 이벤트를 PixiJS 엔진에 전달한다. 엔진에는 렌더링·이동·좌석·리소스 수명주기를 두고 React 및 HTTP 의존성을 도입하지 않는다.

### 이전 순서와 호환 기간

1. R2는 공통 기반과 외부 어댑터, 인증·프로젝트·오피스·설정, 작업·권한·리뷰, 계획·예약·검색, 워커 순으로 진행한다. 프로젝트 이동 R2-22는 인증 R2-07 직후, 정기 리서치 이동 R2-23은 PM 계획 R2-17 직후에 수행한다. 기존 작업 ID와 커밋 단위를 사용한다.
2. R3에서 프론트엔드 기능 경계, R4에서 PixiJS 연결과 엔진 책임을 정리한다. 파일 이동 커밋과 로직 추출 커밋의 검증 결과를 각각 남긴다.
3. `app.main:app`과 `python -m app.tasks.unified_worker --watch`를 유지한다. R2-20에서 워커 구현을 [`app/workers/`](../../backend/app/workers/)로 옮겼으며 기존 CLI 모듈은 각 워커의 `main()`을 호출한다. `app.tasks.command_worker`의 `--role`과 `app.tasks.review_worker`의 기존 인자 및 종료 동작도 보존한다.
4. 이미 사용 중인 GitHub 심볼 재노출은 호환 진입점에서 처리한다. 저수준 GitHub App 클라이언트가 PR 조회·게시 모듈을 역으로 가져오는 경로를 제거한다. 테스트에서 패치하는 함수와 모듈 속성은 이관된 호출이 실제로 조회하는 곳에 연결한다.
5. 내부 호환 모듈은 해당 이전 작업부터 R5-01 검토까지 유지했다. R5-01에서 코드·테스트·README·Compose의 호출처를 대조하고 사용자 승인 범위에 따라 Python 호환 모듈 53개, 이전 모델 설정 import 경로, 프론트엔드 컴포넌트 5곳의 미사용 타입 재노출을 제거했다. 워커 CLI 세 종류와 `app.integrations.github_app`의 GitHub App 호환 import는 유지한다. 운영 진입점 변경은 별도 승인 대상이다.

R2-04에서는 [GitHub 클라이언트](../../backend/app/infrastructure/github/github_client.py)에 App 인증, 설치 토큰, HTTP 요청 및 사용자 저장소 조회를 모았다. PR 조회·게시 모듈이 이 클라이언트를 사용하고, `github_app.py`는 기존 import와 PR 심볼의 지연 재노출을 담당한다. 테스트에서 App 인증이나 프로젝트 연결을 대체할 때는 실제 호출 대상인 `github_client`를 패치한다.

R2-21부터 [통합 레인 분배](../../backend/app/workers/unified_dispatch.py)는 각 레인의 점유·실행 유스케이스를 호출한다. [공통 점유 트랜잭션](../../backend/app/workers/task_claim.py)은 만료 임대 복구, 점유, 상태 이력에 같은 연결을 제공하고 커밋 후 복구 로그를 기록한다. 외부 실행이 끝나면 [명령 결과 저장](../../backend/app/modules/tasks/command_outcome.py)과 [리뷰 결과 저장](../../backend/app/modules/reviews/review_task_repository.py)이 각자의 쓰기 연결에서 현재 임대를 검증하고 이력과 후속 상태를 함께 저장한다.

## 검증 기준과 복귀 조건

| 검증 시점 | 비교 기준 |
| --- | --- |
| 이전 전 기준선 | R0-02 백엔드 64개 테스트와 프런트엔드 lint·타입 검사·번들 통과. R0-03 OpenAPI 36개 경로·41개 작업, SSE 재연결·권한 및 설정 샘플, 15석 계약 기록. R0-04 합성 WAL DB에서 백업 후 격리 복원 확인. R1-01에서 세 워커의 `--help`와 GitHub 심볼 재노출 확인. |
| 파일 이동 | import 및 라우터 등록, Compose·CLI 명령, OpenAPI 문서와 실제 HTTP·SSE, YAML 저장 경로, Alembic head를 이전 결과와 비교한다. 일반 import와 지연 참조를 따로 점검한다. |
| 유스케이스·워커 변경 | 관련 unittest를 실행해 claim 중복, lease 상실, 권한·변경안 결정, DAG 진행, 리뷰 게시 재조정 및 검색 결과를 비교한다. 기존 테스트가 패치하는 위치와 검증 항목을 보존한다. |
| 화면·엔진 변경 | 기존 lint·타입 검사·프로덕션 번들과 15석·이동·SSE 상태·모바일 화면·마운트 해제 시나리오를 비교한다. 실제 브라우저와 Compose의 통합 검증은 R7의 실행 증거로 기록한다. |

R5-02의 [권한 결정 및 오류 로그 회귀 검증](../development/UI_UX_VERIFICATION.md#r5-02-권한-결정-롤백과-api-오류-로그-검증)은 작업 API에서 재시도와 중복 결정을 확인한다. 승인 이력 저장 실패 시 권한 요청·작업 상태·임시 권한 발급을 하나의 트랜잭션으로 롤백하고 승인 이벤트는 커밋 후 기록한다. 외부 공급자 검증은 서비스가 호출하는 경계에서 대체하고, 브라우저 요청 로그는 공용 API 유틸리티에서 오류 응답과 네트워크 예외를 모의해 검증한다.

이전 후 문서 검증 근거와 통합 검증 대기 항목은 [R6 검증 근거](../development/REFACTORING_PLAN.md#104-r6-검증-근거-및-인수-대기-항목)에 연결한다.

검증 명령은 [리팩터링 계획의 품질 게이트](../development/REFACTORING_PLAN.md#5-코드-규칙과-품질-게이트)와 [저장소 권한 규칙](../../AGENTS.md#8-검증-및-보안)에 맞춰 기존 설치 환경에서 실행한다. 계약 차이 또는 원자성 회귀가 확인되면 해당 작업을 멈추고 실패한 명령·경로, 마지막으로 검증한 사용자 커밋 SHA, 되돌릴 커밋 단위를 기록한다. 이전 코드·이미지를 이용한 복귀는 사용자가 수행한다. 운영 데이터·스키마·배포 변경은 별도 승인 범위다.
