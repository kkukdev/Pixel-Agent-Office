# Pixel Agent Office UI/UX 정보 구조 및 화면 흐름

Pixel Agent Office의 현재 정보 구조, 화면 배치와 작업 흐름을 설명합니다. 시각 토큰과 픽셀 에셋 규격은 [디자인 시스템](DESIGN_SYSTEM.md)에서 관리합니다.

## 1. 설계 원칙

1. **오피스 중심 모니터링과 독립 대시보드 유지**: 데스크톱에서는 15석 픽셀 오피스를 메인 스테이지로 두되, 작업 목록·승인·결과 확인 UI는 캔버스 렌더링과 독립적으로 동작해야 합니다.
2. **실제 서버 상태와 연출의 명확한 구분**: 캐릭터 이동·타이핑·모니터 애니메이션은 시각적 피드백을 돕되, 실제 실행·대기·승인 대기·실패 상태는 서버 상태와 상세 패널에 정확히 일치시킵니다.
3. **업무 흐름과 관리 설정 분리**: 자주 사용하는 오피스·작업 지시·작업 목록과 주기적으로 다루는 정기 리서치·모델 설정을 분리해 화면 피로도를 줄입니다.
4. **PC·모바일 조작 일관성**: 캔버스 줌은 PixiJS 뷰포트에만 적용하며 UI 텍스트·입력 폼 크기는 변하지 않습니다. 모바일에서는 공통 버튼, 탭, 워크스페이스의 주요 입력과 캔버스 HUD에 44px 이상 조작 영역을 적용합니다.

## 2. 정보 구조 (IA)

앱 셸은 **상단 HUD 헤더, 상위 화면 3개, 공통 작업 상세 모달**을 조합합니다. 로그인 후 모바일 하단 내비게이션에서 워크스페이스를 `오피스`와 `작업`으로 나누어 전환합니다.

| 영역 | 역할 | 포함 기능과 컴포넌트 |
| --- | --- | --- |
| **상단 HUD 헤더** | 전역 상태 인지 및 화면 전환 | 브랜드 타이틀, 상위 내비게이션, SSE 연결 상태, 실행·대기·승인 대기 카운터, `GitHubAccount` |
| **워크스페이스 (`workspace`)** | 일상 업무 메인 화면 | 오피스 캔버스(`OfficeCanvas`), 선택 에이전트 카드, 명령(`TaskCommandForm`) / PR 리뷰(`ReviewTargetPicker`) 탭, 작업 목록(`TaskList`) |
| **정기 리서치 (`schedules`)** | 반복 조사 예약·회차 관리 | 예약 등록 폼(`ResearchScheduleForm`), 등록된 예약 목록·실행 회차 타임라인(`ResearchSchedules`) |
| **모델 설정 (`models`)** | 공급자 키·역할별 모델 관리 | 공급자 키, 역할별 모델·응답 테스트, 실행 한도, 웹 검색 설정(`ModelSettings`) |
| **작업 상세 모달 (공통)** | 어느 뷰에서든 작업 상세·승인 처리 | 상태·권한·게시 메타 헤더, 승인/변경안 결정 카드(`ReviewPermissionPanel`, `ReviewChangePanel`), PM 하위 작업 타임라인(`TaskPlanDetails`), 검색 조사 요약·참고 출처·마크다운 읽기/원문(`TaskResultViewer`), 공통 모달(`TaskDetailDialog` / `TaskDetailView`) |

### 상태별 초기 화면 정책

- **GitHub 미연결(비로그인)**: 빈 작업 지시 폼과 작업 목록 패널을 숨기고, 오피스 미리보기와 단일 관리자 로그인 안내 카드(권한 범위 안내 포함)를 표시합니다.
- **SSE 재연결 중 / 끊김**: 상단 상태 배지와 앱 본문 상단의 알림 배너에 연결 상태를 표시하고, 재연결 시 작업 데이터를 다시 조회해 캐릭터와 목록을 재동기화합니다.
- **좌석 설정 조회 실패**: 기존 배치를 유지한다는 안내 배너와 `좌석 설정 다시 불러오기` 재시도 버튼을 상단에 표시합니다.

오피스 라우터는 `/api/office/agents`에서 역할별 좌석과 현재 임대가 점유한 좌석을 반환합니다. `/api/events`에서는 최초 연결이나 보관 범위를 벗어난 `Last-Event-ID`에 `task_snapshot`을 보내고, 유효한 커서가 있으면 그 이후의 `task_status_changed`를 순서대로 전송합니다. [오피스 라우터](../../backend/app/modules/office/office_router.py)

## 3. 화면 배치 와이어프레임

### 3.1. 데스크톱 (`64rem` 이상)

```text
+---------------------------------------------------------------------------------+
| [PIXEL AGENT OFFICE] 워크스페이스 · 정기 리서치 · 모델 설정 | SSE LIVE · 실행/대기/승인 |
+---------------------------------------------------------------------------------+
| [필요 시 시스템 알림 배너: SSE 재연결 / 좌석 설정 오류]                                      |
+-------------------------------------------------------+-------------------------+
|                                                       | 작업 지시                  |
|                                                       | [아바타] Developer         |
|              15석 픽셀 오피스 메인 스테이지                 | 실행 좌석 수 · 담당 역할     |
|        (대표실 / 중앙 11석 / 프로젝트실 / 회의실 /         | [에이전트 명령 | PR 리뷰]  |
|         탕비실 / 쇼룸 + 상태 배지 + 선택 하이라이트)        | [명령 입력 / PR 선택 폼]   |
|                                                       | [A 승인 | B 반자율 | C 자율]|
|                                                       | [       명령 보내기      ]|
|                                                       +-------------------------+
|                                                       | 작업 목록                  |
|                                                       | [! 승인 대기 1건 -> 확인] |
|                                                       | [전체][진행][승인][완료][실패] |
|                           [-][100%][+][전체 보기][범례] | - 작업 카드 1 (승인 대기)    |
|                                                       | - 작업 카드 2 (실행 중)    |
+-------------------------------------------------------+-------------------------+
```

- `64rem` 이상에서는 로그인한 워크스페이스의 스테이지와 우측 도크가 나란히 놓입니다. 도크 너비는 `22.5rem`~`27.5rem`입니다. `48rem`~`63.99rem`의 연결된 워크스페이스는 스테이지 아래의 작업 지시·목록을 2열로 배치합니다. `48rem`과 `64rem`은 16px 기준에서 각각 768px, 1024px입니다. [워크스페이스 CSS](../../frontend/src/app/WorkspaceView.css)
- `정기 리서치`와 `모델 설정` 탭 선택 시 메인 영역 전체 폭을 활용해 폼과 목록/카드를 여유 있게 배치합니다.

### 3.2. 모바일 (`48rem` 미만)

```text
+-------------------------------------+
| [PIXEL AGENT OFFICE] · SSE · 계정   |
+-------------------------------------+
|                                     |
|      15석 픽셀 오피스 (핀치 줌/팬)      |
|        (캐릭터 탭 -> 선택 강조)        |
|                                     |
|                   [전체 보기] [범례] |
+-------------------------------------+
| [Avatar] Developer · 중앙 아래 1행   |  <- 좌석 탭 시 노출되는 퀵 액션 시트
|          [실행 중]   [작업 지시 ->]   |
+-------------------------------------+
| [오피스]  [작업 (1)]  [리서치]  [설정] |  <- 하단 고정 내비게이션 바 (버튼 48px 이상)
+-------------------------------------+
```

- 로그인한 상태에서 모바일 `오피스` 탭은 스테이지, `작업` 탭은 지시 폼과 목록을 표시합니다. 오피스 HUD는 `100%`~`250%` 배율의 확대·축소, `전체 보기` 초기화와 범례를 제공합니다. 핀치·드래그는 캔버스 뷰포트에 적용됩니다. [하단 내비게이션](../../frontend/src/app/MobileBottomNav.tsx) · [뷰포트 입력](../../frontend/src/features/office/bindOfficeViewport.ts)
- 작업 상세 모달은 모바일에서 풀스크린 시트(`100dvh`, 하단 `safe-area-inset-bottom` 반영)로 열립니다. 모달을 닫으면 실행 버튼이나 작업 목록 제목으로 포커스를 반환합니다. [작업 상세 모달 CSS](../../frontend/src/features/tasks/TaskDetailDialog.css)

## 4. 핵심 사용자 흐름

### 4.1. 담당 역할 선택과 작업 지시

1. 오피스에서 캐릭터를 누르면 그 좌석의 역할이 선택되고 `에이전트 명령` 탭이 활성화됩니다. 모바일에서 `작업 지시`를 누르면 오피스 하단 시트가 닫히고 작업 화면의 지시 폼으로 이동합니다.
2. 작업 지시 패널의 `담당 역할` 목록에서도 역할을 선택할 수 있습니다. 목록은 역할별 총 좌석과 실행 중인 좌석을 집계하고 선택할 때 유휴 대표 좌석을 우선 표시합니다. [작업 지시 패널](../../frontend/src/features/tasks/TaskDispatchPanel.tsx)
3. 지시문, 권한 모드(`A 승인형`, `B 반자율형` 기본, `C 자율형`)와 웹 검색 모드를 선택해 제출합니다. 요청은 `POST /api/tasks/commands`에 `role_id`와 라우팅 모드를 보냅니다. `pm`은 `orchestrated`로 하위 작업을 계획하고, 다른 역할은 `direct`로 실행합니다. PM에게 검색 모드를 따로 지정하지 않으면 하위 작업이 각 역할의 기본 정책을 사용합니다. [작업 API](../../frontend/src/features/tasks/tasksApi.ts) · [명령 폼 훅](../../frontend/src/features/tasks/useTaskCommandForm.ts)
4. 워커가 역할의 가용 좌석과 실행 한도에 맞춰 작업을 점유합니다. 접수가 성공하면 입력을 비우고 작업 목록을 갱신한 뒤 작업 상세 모달을 엽니다.

- **런타임 선택**: 직접 명령에는 `기본 API`, `프로젝트 규칙으로 자동 선택`, `프로필 직접 선택`이 있습니다. 자동 선택에서 작업에 필요한 기능을 고르면 적용할 프로필이 표시됩니다. 직접 선택에서는 접근 가능한 프로젝트에 허용된 프로필을 고릅니다. 선택한 CLI는 프로젝트에서 승인한 작업 공간을 읽기 전용으로 사용합니다. PM의 하위 작업 런타임 선택은 별도 단계에서 다룹니다. [명령 런타임 선택기](../../frontend/src/features/tasks/TaskRuntimeSelector.tsx)

- **오피스 좌석 동기화**: [워크스페이스 훅](../../frontend/src/app/useOfficeWorkspaceSync.ts)이 SSE 리비전과 작업 상태를 조합합니다. [좌석 조회 훅](../../frontend/src/features/office/useOfficeSeatSettings.ts)은 관리자 연결과 장면 준비 후 조회를 시작하고, 리비전·장면 변경, 재시도 및 연결 해제 시 이전 요청을 중단합니다. 실패 시 마지막 좌석 배치를 유지하고 재시도를 제공합니다.
- **Pixi 장면 연결**: [장면 연결 훅](../../frontend/src/features/office/useOfficeSceneBridge.ts)은 좌석 ID별 배정·임대 외형, 역할별 시각 상태와 선택 좌석을 [Pixi 제어 계약](../../frontend/src/engine/world/createOfficeLayout.ts)에 전달합니다. [캔버스 마운트](../../frontend/src/features/office/mountOfficeCanvas.ts)는 렌더러·장면 생성과 해제를 담당합니다.
- **좌석 상태와 이동**: [좌석 상태 계산](../../frontend/src/engine/world/officeSeatState.ts)은 실제 임대를 우선 표시하고 역할의 보조 상태는 첫 미실행 좌석에 반영합니다. [좌석 렌더링](../../frontend/src/engine/world/officeSeatVisuals.ts)은 계산된 상태를 캐릭터·모니터·말풍선에 적용합니다.
- **이동 시연의 경로와 프레임**: [경로 계산](../../frontend/src/engine/world/officeNavigation.ts)이 발 위치 기준의 A* 경유점과 시선을 제공하고, [이동 시연](../../frontend/src/engine/world/createMovementDemo.ts)이 위치와 걷기 프레임을 갱신합니다. 이동 중 좌석 선택은 하이라이트를 갱신하며, 복귀하면 현재 좌석 상태의 착석 포즈를 적용합니다. 캔버스를 제거할 때 이동·착석 콜백을 Ticker 파괴 전에 해제합니다.

### 4.2. 수동 GitHub PR 리뷰 접수

1. 작업 지시 패널에서 `[GitHub PR 리뷰]` 탭으로 전환합니다.
2. 접근 가능한 허용 저장소 → 열린 PR → 권한 모드(`A`/`B`/`C`)를 선택해 리뷰를 요청합니다.
3. 접수하면 상세 모달이 열립니다. 저장소 선택을 유지하고 PR 번호·권한·검색 모드를 초기화해 같은 저장소의 다른 PR을 이어서 선택할 수 있습니다. [PR 리뷰 선택기](../../frontend/src/features/reviews/ReviewTargetPicker.tsx)

### 4.3. 승인·요구사항 변경안 의사결정

1. `waiting_approval`, `waiting_change_approval`, `waiting_change_decision`은 상단 HUD와 작업 목록의 결정 대기에 집계됩니다. [좌석 상태 계산](../../frontend/src/engine/world/officeSeatState.ts)은 임대와 역할 상태를 바탕으로 캔버스의 시각 상태를 따로 계산합니다.
2. 알림 바 또는 작업 카드를 클릭해 작업 상세 모달을 엽니다.
3. 모달 상단의 강조 의사결정 카드에서 도구 행동·대상 저장소·사유 또는 요구사항 변경안·예상 영향을 확인하고 `승인` / `거절` / 후속 방향(`다른 방법 탐색`, `PM 재계획`, `작업 중단`)을 선택합니다.
4. 처리 결과 피드백이 표시되고 서버 최신 상태가 모달·작업 목록·오피스 캐릭터에 반영됩니다.

### 4.4. 작업 결과 읽기 모드와 원문 보기

프로필을 지정한 작업의 상세에는 실행 런타임, 선택 이유, 진행 상태, 실패 사유가 표시됩니다. 공급자가 구독 한도 갱신 시각을 알려주면 브라우저 현지 시각으로 표시합니다. [실행 런타임 카드](../../frontend/src/features/tasks/TaskRuntimeCard.tsx)

1. 결과가 있는 작업 상세는 [작업 결과 뷰어](../../frontend/src/features/tasks/TaskResultViewer.tsx)를 사용합니다. `읽기 모드`는 제목·표·목록·코드와 분리된 참고 출처를 표시합니다. 마크다운 렌더러는 링크 URL을 필터링하고 HTTPS 이미지에만 이미지 렌더링을 적용합니다.
2. `원문 보기`로 마크다운 원본을 확인하고 `원문 복사`로 복사할 수 있습니다. PM 계획은 브레드크럼과 단계별 타임라인을 통해 같은 모달에서 부모·하위 작업으로 이동합니다.
3. `search_trace.status`가 `searched`이면 결과 헤더에 검색 회전 수를 표시하고 본문 추출과 출처가 있을 때 각각의 건수를 덧붙입니다. 회전 기록이 있으면 조사 과정에 종료 사유와 회전별 쿼리·본문 추출 건수를 표시합니다. 원문 보기에서도 조사 과정이 보입니다. 검색 요약 배지가 없고 마크다운에 출처가 있으면 출처 건수를 표시합니다. [검색 이력 타입과 검증](../../frontend/src/features/tasks/taskDetailValidation.ts)

### 4.5. 정기 리서치 및 모델 설정 관리

- **정기 리서치**: 상단/하단 내비게이션에서 `정기 리서치`로 이동해 예약 등록(`지정 시각 시작` vs `지정 시각까지 전달 목표`)과 등록 예약의 일시 중지·재개·삭제(공통 확인 다이얼로그)·회차별 정시/지연 전달 이력을 관리합니다. [정기 리서치 기능](../../frontend/src/features/research/)에서 [예약 API](../../frontend/src/features/research/researchScheduleApi.ts)를 공유하며, [등록 폼 훅](../../frontend/src/features/research/useResearchScheduleForm.ts)·[예약 목록 훅](../../frontend/src/features/research/useResearchScheduleList.ts)·[회차 타임라인 훅](../../frontend/src/features/research/useResearchRunTimeline.ts)으로 비동기 요청 취소와 SSE·주기 재조회 상태를 분리합니다.
- **모델 설정**: `모델 설정` 화면에서 공급자별 API 키 상태(설정됨/미설정, 키 교체·삭제, 모델 목록 조회)와 역할별 주/예비 모델·응답 테스트·적용 동시 실행 한도를 분리된 영역에서 관리합니다. 화면 조합과 키 카드·모델 입력은 [모델 설정 기능](../../frontend/src/features/settings/model/)이 담당하며, 실행 한도와 웹 검색 패널은 모델 설정의 기존 하위 탭으로 연결됩니다.
  - [모델 설정 API](../../frontend/src/features/settings/model/modelSettingsApi.ts)는 공급자 키·카탈로그·응답 확인·역할 저장 요청을 구성합니다. 공급자별 카탈로그는 [조회 훅](../../frontend/src/features/settings/model/useModelSettings.ts)이 최신 요청을 추적하고, [역할 폼 훅](../../frontend/src/features/settings/model/useRoleModelForm.ts)은 슬롯 초안과 검증·테스트 결과를 관리합니다. 폼을 떠나면 테스트를 취소하며, 저장 중인 변경은 결과를 원래 역할에 반영합니다.
  - **런타임 탭**에서 등록된 CLI 프로필의 개인 계정 로그인과 유료 구독 실행 준비 상태를 확인합니다. API 키 설정은 `공급자 & API 키` 탭에서 확인합니다. [런타임 상태 패널](../../frontend/src/features/settings/runtime/RuntimeSettingsPanel.tsx)
  - 런타임 탭의 **구독 실행기**에서 운영자가 준비한 Codex·Antigravity 실행기를 등록·변경·해제할 수 있습니다. 미등록, 연결 확인 필요, 계정 로그인 대기와 로그인 확인을 표시하며 모델별 실행 준비 상태는 아래 프로필에서 확인합니다. [실행기 등록 화면](../../frontend/src/features/settings/runtime/RuntimeRunnerSettings.tsx)
  - Codex 실행기를 등록하면 **ChatGPT로 로그인**에서 공식 동의 페이지를 새 탭으로 엽니다. 설정 화면에서 동의 대기, 취소·만료·거절과 연결된 개인 유료 플랜의 확인 여부를 표시합니다. **ChatGPT 연결 해제**는 실행기에서 계정을 로그아웃합니다. [로그인 및 콜백 준비](../../agent-server/README.md#브라우저-동의와-상태-확인)
  - Antigravity 실행기의 **Google로 로그인**에서 공식 CLI 세션을 시작하고 Google 동의 페이지를 열어 발급받은 일회용 승인 코드를 제출합니다. 화면에서 세션을 취소하거나 **Google 연결 확인**으로 상태를 갱신할 수 있습니다. 로그인 시작 시 기존 모델 편집을 닫습니다. 계정 변경에 필요한 로그아웃은 전용 실행기에서 진행합니다. [Antigravity 로그인 절차](../../agent-server/README.md#오피스의-google-로그인-확인과-계정-변경)
  - 구독 프로필은 계정 상태와 별도로 개인 유료 플랜, 추가 크레딧 차단, 기본 포함량을 표시합니다. 한도 소진 시 공급자가 알려 준 갱신 시각을 표시합니다. 브라우저로 돌아오거나 갱신 시각이 되면 서버 상태를 다시 읽으며, 서버에서 실행 준비가 확인되면 직접·자동 선택 명령을 제출할 수 있습니다. [구독 준비 상태 계약](MULTI_RUNTIME_ARCHITECTURE.md#6-docker-및-인증)
  - Codex·Antigravity 프로필의 `모델 설정 편집`에서 연결된 실행기가 로그인한 계정의 모델과 모델별 추론 강도를 선택합니다. `모델 기본값`을 선택하면 강도를 따로 지정하지 않습니다. 조회가 실패하면 기존 저장값을 표시하고 저장을 비활성화합니다. Antigravity는 구독량이 소진된 경우에도 설정을 저장할 수 있으며, 실행 상태는 한도 갱신 전까지 소진으로 표시됩니다. Codex는 설정 저장 이후에도 P4-06 전까지 실행 차단 상태를 표시합니다. [구독 CLI 모델 설정 폼](../../frontend/src/features/settings/runtime/SubscriptionProfileForm.tsx)
  - [실행 한도 기능](../../frontend/src/features/settings/scheduler/)은 전역·모델별 한도 패널과 역할별 한도 카드를 조합합니다. 전역은 1 이상, 모델별은 0 이상, 역할별은 0부터 배정 좌석 수까지 입력할 수 있습니다. 역할이나 모델의 한도가 0이면 해당 범위에서 새 작업 점유를 중지합니다.
  - [웹 검색 설정 기능](../../frontend/src/features/settings/web-search/)은 Tavily·Brave API 키 관리·테스트 검색 카드와 기본 검색·본문 추출·다회전 루프·역할별 기본 모드 폼을 분리합니다. 정책 초안의 범위와 교차 예산(전체 본문 총량 ≥ URL당 최대 길이, 총 쿼리 상한 ≥ 최대 회전 수)을 검증하며, 작업·리뷰·정기 리서치의 역할 기본값 조회([webSearchMode.ts](../../frontend/src/features/tasks/webSearchMode.ts))는 같은 검색 설정 API를 공유합니다.

## 5. 구현 경계와 API 계약

- `GET /api/tasks`의 [작업 요약 응답](../../backend/app/modules/tasks/task_schemas.py)은 `task_id`, `target_repo_id`, `status`와 작업 유형·역할·요약·PR 번호·권한 모드·생성 시각을 제공합니다.
- 작업 목록과 SSE의 `task_snapshot`은 동일한 작업 요약 모델을 사용합니다. 작업 상세의 검색 이력은 저장된 값이 없거나 형식이 유효하지 않으면 `null`을 반환합니다. [작업 조회 서비스](../../backend/app/modules/tasks/service.py)
- 프런트엔드 작업 지시와 목록은 [작업 API](../../frontend/src/features/tasks/tasksApi.ts)와 [명령 폼 훅](../../frontend/src/features/tasks/useTaskCommandForm.ts)으로 요청·중복 전송 방지·PM/직접 라우팅 상태를 분리합니다. 작업 목록(`limit=20`)과 상단 요약 카운트(`limit=100`)는 같은 목록 endpoint 계약을 공유하며, [워크스페이스 화면](../../frontend/src/app/WorkspaceView.tsx)은 [작업 기능 진입점](../../frontend/src/features/tasks/index.ts)으로 조합합니다.
- 작업 상세에 스냅샷 프로젝트 참조가 있으면 [Workspace Explorer](../../frontend/src/features/workspace/WorkspaceExplorer.tsx)를 엽니다. 패널을 펼칠 때 스냅샷을 조회하며, 같은 작업의 봉인 체크섬을 트리와 파일 요청에 사용합니다. 비교 작업 ID를 제출하면 승인된 기준 스냅샷을 확인하고 현재·기준 파일 목록 및 diff를 표시합니다. 탐색 대상이 바뀌거나 패널을 접으면 이전 조회를 취소합니다. [Workspace API](../operations/DEPLOYMENT_GUIDE.md#workspace-스냅샷-읽기-api)
- Explorer를 펼친 동안 작업별 스냅샷 SSE를 구독합니다. 봉인 대기 작업은 게시 알림 뒤 새로 조회하며, 탐색 중의 파일·폴더·비교 기준은 재연결에도 유지합니다. 파일 다운로드에는 현재 파일을 읽을 때 사용한 체크섬을 전달합니다.
- [Live Preview](../../frontend/src/features/preview/PreviewControls.tsx)는 Explorer에서 선택한 현재 봉인본을 실행하고 빌드·HTTP 준비·중지·실패 상태를 표시합니다. 승인된 동일 스냅샷의 준비 상태에서 **새 탭에서 열기**가 제공됩니다. 재빌드 중에는 이전 주소를 숨기며, 실행 이력과 선택한 스냅샷이 다를 때에는 상태 조회와 중지를 제공합니다. [인증된 Preview 운영](../operations/DEPLOYMENT_GUIDE.md#인증된-preview-진입)
- **Preview 콘솔**을 펼치면 해당 실행의 로그와 빌드·HTTP 검사 결과를 읽기 전용으로 표시합니다. 로그는 단계와 정규화된 실패 원인으로 구성하며, 재연결 때 이미 표시한 행을 다시 추가하지 않습니다. **산출물**에는 같은 스냅샷에서 보관한 리포트와 변경 사항의 크기·만료 시각·다운로드가 표시됩니다. [콘솔 및 산출물 운영](../operations/DEPLOYMENT_GUIDE.md#읽기-전용-preview-콘솔)
- 작업 상세 모달([TaskDetailDialog.tsx](../../frontend/src/features/tasks/TaskDetailDialog.tsx))은 일반 작업·PM 계획·정기 리서치·PR 리뷰 공통의 [작업 상세 뷰](../../frontend/src/features/tasks/TaskDetailView.tsx)·[상세 훅](../../frontend/src/features/tasks/useTaskDetail.ts)·[헤더](../../frontend/src/features/tasks/TaskDetailHeader.tsx)·[우선순위 카드](../../frontend/src/features/tasks/TaskPriorityCard.tsx)·[상세 검증](../../frontend/src/features/tasks/taskDetailValidation.ts)을 `features/tasks/`에서 소유하고, 권한·변경안 결정 및 PR 리뷰 게시 카드([ReviewPublicationCard.tsx](../../frontend/src/features/reviews/ReviewPublicationCard.tsx))만 `features/reviews/`에서 연결합니다.
- 앱 셸([App.tsx](../../frontend/src/App.tsx))과 `frontend/src/app/`은 [공통 조합 타입](../../frontend/src/app/appTypes.ts)을 기준으로 내비게이션·워크스페이스 상태를 공유하며, 각 기능([auth](../../frontend/src/features/auth/index.ts)·[office](../../frontend/src/features/office/index.ts)·[tasks](../../frontend/src/features/tasks/index.ts)·[research](../../frontend/src/features/research/index.ts)·[settings/model](../../frontend/src/features/settings/model/index.ts))의 공개 진입점만 참조합니다. `shared/`와 `engine/`은 기능 모듈을 참조하지 않습니다.
- PM 타임라인은 계획 조회 API의 하위 단계·선행 작업을 표시합니다. 선행 단계가 완료되면 후속 단계가 대기열에 들어가고, 실패가 전파되면 해당 후속 단계가 차단됩니다. [PM 계획 저장소](../../backend/app/modules/orchestration/plan_repository.py)
- 스냅샷 QA를 요청한 PM 작업은 상세에서 재작업 횟수와 Gemini 판정·근거를 표시합니다. 검토가 결정 대기 상태이면 확인 대화상자로 재작업이나 최종 채택을 승인하거나 거절할 수 있습니다. [스냅샷 QA 카드](../../frontend/src/features/tasks/TaskSnapshotQaCard.tsx)
- 정기 리서치 화면은 예약과 회차 조회에서 전달 목표, 작업 상태, 시도 이력을 표시합니다. [예약 라우터](../../backend/app/modules/scheduling/research_schedule_router.py)
- 이 화면의 과거 브라우저 회귀 검증과 인수 항목은 [UI/UX 검증 기록](../development/UI_UX_VERIFICATION.md)에서 확인할 수 있습니다.
