# Pixel Agent Office UI/UX 정보 구조 및 화면 흐름

Pixel Agent Office의 웹 UI/UX 개편을 위한 정보 구조(IA), 화면 배치, 핵심 사용자 흐름을 정의합니다. 본 문서는 1인 셀프호스팅 환경의 PC·모바일 실사용성과 16비트 픽셀 오피스 시각화를 균형 있게 구현하기 위한 기준 문서입니다.

## 1. 설계 원칙

1. **오피스 중심 모니터링과 독립 대시보드 유지**: 데스크톱에서는 15석 픽셀 오피스를 메인 스테이지로 두되, 작업 목록·승인·결과 확인 UI는 캔버스 렌더링과 독립적으로 동작해야 합니다.
2. **실제 서버 상태와 연출의 명확한 구분**: 캐릭터 이동·타이핑·모니터 애니메이션은 시각적 피드백을 돕되, 실제 실행·대기·승인 대기·실패 상태는 서버 상태와 상세 패널에 정확히 일치시킵니다.
3. **업무 흐름과 관리 설정 분리**: 자주 사용하는 오피스·작업 지시·작업 목록과 주기적으로 다루는 정기 리서치·모델 설정을 분리해 화면 피로도를 줄입니다.
4. **PC·모바일 조작 일관성**: 캔버스 줌은 PixiJS 뷰포트에만 적용하며 UI 텍스트·입력 폼 크기는 변하지 않습니다. 모바일 조작 요소는 44px 이상 터치 영역을 보장합니다.

## 2. 정보 구조 (IA)

기존 단일 세로 스크롤 구조를 **상단 HUD 헤더 + 3개 상위 뷰 + 공통 작업 상세 모달** 구조로 재편합니다.

| 영역 | 역할 | 포함 기능 및 기존 컴포넌트 매핑 |
| --- | --- | --- |
| **상단 HUD 헤더** | 전역 상태 인지 및 화면 전환 | 브랜드 타이틀, 상위 내비게이션, SSE 연결 상태, 실행·대기·승인 대기 카운터, `GitHubAccount` |
| **워크스페이스 (`workspace`)** | 일상 업무 메인 화면 | 오피스 캔버스(`OfficeCanvas`), 선택 에이전트 카드, 명령(`TaskCommandForm`) / PR 리뷰(`ReviewTargetPicker`) 탭, 작업 목록(`TaskList`) |
| **정기 리서치 (`schedules`)** | 반복 조사 예약·회차 관리 | 예약 등록 폼(`ResearchScheduleForm`), 등록된 예약 목록·실행 회차 타임라인(`ResearchSchedules`) |
| **모델 설정 (`models`)** | 공급자 키·역할별 모델 관리 | 공급자 API 키 관리, 모델 목록 조회·응답 테스트, 역할별 주/예비 모델 및 동시 실행 한도(`ModelSettings`) |
| **작업 상세 모달 (공통)** | 어느 뷰에서든 작업 상세·승인 처리 | 상태·권한·게시 메타 헤더, 승인/변경안 결정 카드(`ReviewPermissionPanel`, `ReviewChangePanel`), PM 하위 작업 타임라인(`TaskPlanDetails`), 마크다운 읽기/원문 뷰어(`ReviewTaskDetail`, `TaskDetailDialog`) |

### 상태별 초기 화면 정책

- **GitHub 미연결(비로그인)**: 빈 작업 지시 폼과 작업 목록 패널을 숨기고, 오피스 미리보기와 단일 관리자 로그인 안내 카드(권한 범위 안내 포함)를 표시합니다.
- **SSE 재연결 중 / 끊김**: 상단 상태 배지 색상과 함께 워크스페이스 상단에 알림 배너를 표시하고, 재연결 시 작업 데이터를 다시 조회해 캐릭터와 목록을 재동기화합니다.
- **좌석 설정 조회 실패**: 기존 배치를 유지한다는 안내 배너와 `좌석 설정 다시 불러오기` 재시도 버튼을 상단에 표시합니다.

오피스 라우터는 `/api/office/agents`에서 역할별 좌석과 현재 임대가 점유한 좌석을 반환합니다. `/api/events`에서는 최초 연결이나 보관 범위를 벗어난 `Last-Event-ID`에 `task_snapshot`을 보내고, 유효한 커서가 있으면 그 이후의 `task_status_changed`를 순서대로 전송합니다. [오피스 라우터](../backend/app/modules/office/office_router.py)

## 3. 화면 배치 와이어프레임

### 3.1. 데스크톱 (`>= 1024px`)

```text
+---------------------------------------------------------------------------------+
| [Pixel Logo] PIXEL AGENT OFFICE | Workspace | Schedules | Models | LIVE | 2R 3Q 1A | @user |
+---------------------------------------------------------------------------------+
| [필요 시 시스템 알림 배너: SSE 재연결 / 좌석 설정 오류]                                      |
+-------------------------------------------------------+-------------------------+
|                                                       | SELECTED AGENT & INPUT  |
|                                                       | [Avatar] Developer      |
|              15석 픽셀 오피스 메인 스테이지                 |          Running · 좌석  |
|        (대표실 / 중앙 11석 / 프로젝트실 / 회의실 /         | [에이전트 명령 | PR 리뷰]  |
|         탕비실 / 쇼룸 + 상태 배지 + 선택 하이라이트)        | [명령 입력 / PR 선택 폼]   |
|                                                       | [A 승인 | B 반자율 | C 자율]|
|                                                       | [       명령 보내기      ]|
|                                                       +-------------------------+
|                                                       | TASK QUEUE              |
|                                                       | [! 승인 대기 1건 -> 확인] |
|                                                       | [전체][진행][승인][완료]    |
|                                 [+][-][100%][Fit][범례] | - 작업 카드 1 (승인 대기)  |
|                                                       | - 작업 카드 2 (실행 중)    |
+-------------------------------------------------------+-------------------------+
```

- `768px ~ 1023px` 중간 폭에서는 우측 도크 최소 너비(`360px`) 확보가 어려우면 오피스 스테이지 아래로 작업 지시·목록 도크를 2열 그리드로 배치합니다.
- `정기 리서치`와 `모델 설정` 탭 선택 시 메인 영역 전체 폭을 활용해 폼과 목록/카드를 여유 있게 배치합니다.

### 3.2. 모바일 (`< 768px`)

```text
+-------------------------------------+
| [Logo] PIXEL OFFICE    [● LIVE] @u  |
+-------------------------------------+
|                                     |
|      15석 픽셀 오피스 (핀치 줌/팬)      |
|        (캐릭터 탭 -> 선택 강조)        |
|                                     |
|                       [Fit] [범례]   |
+-------------------------------------+
| [Avatar] Developer · 중앙 아래 1행   |  <- 좌석 탭 시 노출되는 퀵 액션 시트
|          [실행 중]   [작업 지시 ->]   |
+-------------------------------------+
| [오피스]  [작업 (1)]  [리서치]  [설정] |  <- 하단 고정 내비게이션 바 (44px+)
+-------------------------------------+
```

- 모바일에서는 `워크스페이스`를 **오피스 탭**과 **작업 탭**으로 분리해 한 화면에 한 가지 조작만 집중할 수 있게 합니다.
- 작업 상세 모달은 모바일에서 풀스크린 시트(`100dvh`, 하단 `safe-area-inset-bottom` 반영)로 열립니다.

## 4. 핵심 사용자 흐름

### 4.1. 좌석 선택 및 작업 지시 (직접 명령 / PM 자동 계획)

1. 사용자가 오피스 캔버스에서 캐릭터를 클릭(모바일은 탭)하거나 작업 지시 패널의 좌석 셀렉트에서 좌석을 고릅니다.
2. 캔버스 해당 좌석에 픽셀 선택 프레임이 표시되고, 우측 컨텍스트 카드(모바일은 하단 퀵 액션 시트)에 캐릭터 아바타·역할·상태·라우팅 방식(`직접 명령` 또는 `PM 자동 계획`)이 즉시 반영됩니다.
3. `[에이전트 명령]` 탭에서 지시문을 입력하고 권한 모드(`A 승인형` / `B 반자율형 기본` / `C 자율형`)를 선택해 제출합니다.
4. 접수 직후 작업 목록이 갱신되고 해당 작업의 상세 모달이 열려 진행 상태를 바로 확인할 수 있습니다.

- **오피스 좌석 동기화**: [워크스페이스 훅](../frontend/src/app/useOfficeWorkspaceSync.ts)이 SSE 리비전과 작업 상태를 조합합니다. [좌석 조회 훅](../frontend/src/features/office/useOfficeSeatSettings.ts)은 관리자 연결과 장면 준비 후 조회를 시작하고, 리비전·장면 변경, 재시도 및 연결 해제 시 이전 요청을 중단합니다. 실패 시 마지막 좌석 배치를 유지하고 재시도를 제공합니다.
- **Pixi 장면 연결**: [장면 연결 훅](../frontend/src/features/office/useOfficeSceneBridge.ts)은 좌석 ID별 배정·임대 외형, 역할별 시각 상태와 선택 좌석을 [Pixi 제어 계약](../frontend/src/engine/world/createOfficeLayout.ts)에 전달합니다. 장면 제어는 React와 HTTP에 의존하지 않습니다.

- **좌석 상태와 이동**: [좌석 상태 계산](../frontend/src/engine/world/officeSeatState.ts)은 실제 임대를 우선 표시하고 역할의 보조 상태는 첫 미실행 좌석에 반영합니다. [좌석 렌더링](../frontend/src/engine/world/officeSeatVisuals.ts)은 계산된 상태를 캐릭터·모니터·말풍선에 적용합니다.
- **이동 시연의 경로와 프레임**: [경로 계산](../frontend/src/engine/world/officeNavigation.ts)이 발 위치 기준의 A* 경유점과 시선을 제공하고, [이동 시연](../frontend/src/engine/world/createMovementDemo.ts)이 위치와 걷기 프레임을 갱신합니다. 이동 중 좌석 선택은 하이라이트를 갱신하며, 복귀하면 현재 좌석 상태의 착석 포즈를 적용합니다. 캔버스를 제거할 때 이동·착석 콜백을 Ticker 파괴 전에 해제합니다.

### 4.2. 수동 GitHub PR 리뷰 접수

1. 작업 지시 패널에서 `[GitHub PR 리뷰]` 탭으로 전환합니다.
2. 접근 가능한 허용 저장소 → 열린 PR → 권한 모드(`A`/`B`/`C`)를 선택해 리뷰를 요청합니다.
3. 접수 완료 후 상세 모달이 열리며, 모달을 닫고 돌아왔을 때 같은 저장소의 다른 PR을 바로 연속 선택할 수 있도록 입력 상태를 자연스럽게 초기화합니다.

### 4.3. 승인·요구사항 변경안 의사결정

1. 작업이 `waiting_approval`, `waiting_change_approval`, `waiting_change_decision` 상태에 들어가면 상단 HUD 카운터, 작업 목록 상단 알림 바, 오피스 캐릭터 상태 아이콘에 즉시 표시됩니다.
2. 알림 바 또는 작업 카드를 클릭해 작업 상세 모달을 엽니다.
3. 모달 상단의 강조 의사결정 카드에서 도구 행동·대상 저장소·사유 또는 요구사항 변경안·예상 영향을 확인하고 `승인` / `거절` / 후속 방향(`다른 방법 탐색`, `PM 재계획`, `작업 중단`)을 선택합니다.
4. 처리 결과 피드백이 표시되고 서버 최신 상태가 모달·작업 목록·오피스 캐릭터에 반영됩니다.

### 4.4. 작업 결과 읽기 모드와 원문 보기

1. 완료된 작업 상세 모달은 결과를 기본적으로 **안전한 마크다운 읽기 모드**로 렌더링해 제목·표·목록·코드 블록을 읽기 쉽게 표시합니다.
2. 결과에 포함된 임의 HTML이나 스크립트는 실행되지 않도록 살균 처리합니다.
3. 사용자가 결과 헤더의 `[읽기 모드 | 원문 보기]` 토글로 마크다운 원문을 확인하거나 `복사` 버튼으로 전체 결과를 복사할 수 있습니다.
4. PM 복합 작업인 경우 상위↔하위 작업 브레드크럼과 단계별 워크플로 타임라인으로 모달 안에서 바로 이동합니다.

### 4.5. 정기 리서치 및 모델 설정 관리

- **정기 리서치**: 상단/하단 내비게이션에서 `정기 리서치`로 이동해 예약 등록(`지정 시각 시작` vs `지정 시각까지 전달 목표`)과 등록 예약의 일시 중지·재개·삭제(공통 확인 다이얼로그)·회차별 정시/지연 전달 이력을 관리합니다. [정기 리서치 기능](../frontend/src/features/research/)에서 [예약 API](../frontend/src/features/research/researchScheduleApi.ts)를 공유하며, [등록 폼 훅](../frontend/src/features/research/useResearchScheduleForm.ts)·[예약 목록 훅](../frontend/src/features/research/useResearchScheduleList.ts)·[회차 타임라인 훅](../frontend/src/features/research/useResearchRunTimeline.ts)으로 비동기 요청 취소와 SSE·주기 재조회 상태를 분리합니다.
- **모델 설정**: `모델 설정` 화면에서 공급자별 API 키 상태(설정됨/미설정, 키 교체·삭제, 모델 목록 조회)와 역할별 주/예비 모델·응답 테스트·적용 동시 실행 한도를 분리된 영역에서 관리합니다. 화면 조합과 키 카드·모델 입력은 [모델 설정 기능](../frontend/src/features/settings/model/)이 담당하며, 실행 한도와 웹 검색 패널은 모델 설정의 기존 하위 탭으로 연결됩니다.
  - [모델 설정 API](../frontend/src/features/settings/model/modelSettingsApi.ts)는 공급자 키·카탈로그·응답 확인·역할 저장 요청을 구성합니다. 공급자별 카탈로그는 [조회 훅](../frontend/src/features/settings/model/useModelSettings.ts)이 최신 요청을 추적하고, [역할 폼 훅](../frontend/src/features/settings/model/useRoleModelForm.ts)은 슬롯 초안과 검증·테스트 결과를 관리합니다. 폼을 떠나면 테스트를 취소하며, 저장 중인 변경은 결과를 원래 역할에 반영합니다.
  - [실행 한도 기능](../frontend/src/features/settings/scheduler/)은 전역·모델별 한도 패널과 역할별 한도 카드를 조합합니다. 전역은 1 이상, 모델별은 0 이상, 역할별은 0부터 배정 좌석 수까지 입력할 수 있습니다. 역할이나 모델의 한도가 0이면 해당 범위에서 새 작업 점유를 중지합니다.
  - [웹 검색 설정 기능](../frontend/src/features/settings/web-search/)은 Tavily·Brave API 키 관리·테스트 검색 카드와 기본 검색·본문 추출·다회전 루프·역할별 기본 모드 폼을 분리합니다. 정책 초안의 범위와 교차 예산(전체 본문 총량 ≥ URL당 최대 길이, 총 쿼리 상한 ≥ 최대 회전 수)을 검증하며, 작업·리뷰·정기 리서치의 역할 기본값 조회([webSearchMode.ts](../frontend/src/features/tasks/webSearchMode.ts))는 같은 검색 설정 API를 공유합니다.

## 5. 구현 단계 연계 메모

- **호환성 유지 API 확장**: 4단계 작업 목록 카드 개편 시 백엔드 `GET /api/tasks`의 `TaskSummary`에 선택적 요약 필드(작업 유형, 담당 역할, 명령/PR 요약, 생성 시각)를 추가하되 기존 `task_id`, `target_repo_id`, `status` 계약은 그대로 유지합니다.
- 작업 목록과 SSE의 `task_snapshot`은 동일한 작업 요약 모델을 사용합니다. 작업 상세의 검색 이력은 저장된 값이 없거나 형식이 유효하지 않으면 `null`을 반환합니다. [작업 조회 서비스](../backend/app/modules/tasks/service.py)
- 프런트엔드 작업 지시와 목록은 [작업 API](../frontend/src/features/tasks/tasksApi.ts)와 [명령 폼 훅](../frontend/src/features/tasks/useTaskCommandForm.ts)으로 요청·중복 전송 방지·PM/직접 라우팅 상태를 분리합니다. 작업 목록(`limit=20`)과 상단 요약 카운트(`limit=100`)는 같은 목록 endpoint 계약을 공유하며, [워크스페이스 화면](../frontend/src/app/WorkspaceView.tsx)은 [작업 기능 진입점](../frontend/src/features/tasks/index.ts)으로 조합합니다.
- 작업 상세 모달([TaskDetailDialog.tsx](../frontend/src/features/tasks/TaskDetailDialog.tsx))은 일반 작업·PM 계획·정기 리서치·PR 리뷰 공통의 [작업 상세 뷰](../frontend/src/features/tasks/TaskDetailView.tsx)·[상세 훅](../frontend/src/features/tasks/useTaskDetail.ts)·[헤더](../frontend/src/features/tasks/TaskDetailHeader.tsx)·[우선순위 카드](../frontend/src/features/tasks/TaskPriorityCard.tsx)·[상세 검증](../frontend/src/features/tasks/taskDetailValidation.ts)을 `features/tasks/`에서 소유하고, 권한·변경안 결정 및 PR 리뷰 게시 카드([ReviewPublicationCard.tsx](../frontend/src/features/reviews/ReviewPublicationCard.tsx))만 `features/reviews/`에서 연결합니다.
- 앱 셸([App.tsx](../frontend/src/App.tsx))과 `frontend/src/app/`은 [공통 조합 타입](../frontend/src/app/appTypes.ts)을 기준으로 내비게이션·워크스페이스 상태를 공유하며, 각 기능([auth](../frontend/src/features/auth/index.ts)·[office](../frontend/src/features/office/index.ts)·[tasks](../frontend/src/features/tasks/index.ts)·[research](../frontend/src/features/research/index.ts)·[settings/model](../frontend/src/features/settings/model/index.ts))의 공개 진입점만 참조합니다. `shared/`와 `engine/`은 기능 모듈을 참조하지 않습니다.
- PM 타임라인은 계획 조회 API의 하위 단계·선행 작업을 표시합니다. 선행 단계가 완료되면 후속 단계가 대기열에 들어가고, 실패가 전파되면 해당 후속 단계가 차단됩니다. [PM 계획 저장소](../backend/app/modules/orchestration/plan_repository.py)
- 정기 리서치 화면은 예약과 회차 조회에서 전달 목표, 작업 상태, 시도 이력을 표시합니다. [예약 라우터](../backend/app/modules/scheduling/research_schedule_router.py)
- **상세 시각 디자인·에셋 규격**: 컬러 토큰, 타이포그래피, 16px 기존 에셋 활용 및 보강 소품 규격은 다음 단계 문서(`docs/DESIGN_SYSTEM.md`)에서 정의합니다.
