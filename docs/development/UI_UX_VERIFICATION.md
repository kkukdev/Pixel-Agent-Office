# Pixel Agent Office UI/UX 검증 가이드와 실행 기록

Pixel Agent Office의 UI/UX 검증 방법과 이전 실행 기록입니다. 화면 배치와 사용자 흐름은 [UI/UX 아키텍처](../architecture/UI_UX_ARCHITECTURE.md)에서 확인합니다.

## 현행 검증 방법

[README의 테스트 및 빌드 검증](../../README.md#4-테스트-및-빌드-검증)에 백엔드·프론트엔드 작업 디렉터리별 재현 명령을 모아 두었습니다. 로컬에서는 이미 준비한 환경을 사용합니다. 필요한 의존성의 설치·동기화와 Git 커밋·푸시·PR 작업은 사용자가 직접 수행합니다. [의존성 설치 규칙](../../AGENTS.md#7-의존성-및-설치-명령-실행-권한-필수) · [Git 작업 권한](../../AGENTS.md#61-사용자-전용-git-변경-권한)

| 확인 항목 | 실행 위치와 확인 방법 |
| --- | --- |
| `Backend checks` | GitHub Actions의 `backend/`에서 Python import 경계 검사와 전체 unittest 실행 |
| `Frontend checks` | GitHub Actions의 `frontend/`에서 import 경계 검사, `pnpm run lint`, `node --test tests/apiClientLogging.test.mjs`, `pnpm run build` 실행. `build`에는 타입 검사와 프로덕션 번들이 포함됨 |
| 브라우저·실사용 시나리오 | 테스트 환경에서 로그인, 역할 지시와 승인, SSE 재연결, 결과 모달, 모바일 화면 전환과 핀치 줌을 조작해 확인. 브라우저·화면 크기·사용한 테스트 환경 및 결과 기록 |

[CI 워크플로](../../.github/workflows/ci.yml)는 GitHub 호스팅 러너에서 lockfile을 기반으로 의존성을 준비합니다. [PR 템플릿](../../.github/pull_request_template.md)의 자동 검사 항목은 해당 PR의 Checks 결과를 기준으로 확인합니다. 수동 시나리오는 재현 환경과 실제 결과를 따로 기록합니다. 실행한 검사는 기준 커밋과 함께 보고하고, 실패·미실행 항목에는 원인이나 범위를 적습니다.

UI 정적 회귀만 재현하려면 `backend/`에서 다음 명령을 실행합니다.

```sh
uv run --no-sync python -B -m unittest discover -s tests -p test_ui_ux_regression.py -v
```

이 회귀 테스트는 15석 ID, 에셋, 작업 요약 응답, 주요 라우트 등록과 마크다운·다이얼로그 규칙을 검사합니다. 브라우저 세션과 실서비스 연동 결과는 수동 기록에 남깁니다. [UI 회귀 테스트](../../backend/tests/test_ui_ux_regression.py)

### PM 스냅샷 QA 검증

`backend/` 테스트 환경에서 `uv run --no-sync python -B -m unittest discover -s tests -p test_snapshot_qa_flow.py -v`로 모의 공급자와 임시 SQLite의 계획·검토·재작업·종료 흐름을 검증합니다. 테스트는 같은 스냅샷으로 진행되는 채택과 거절, 동시 승인 요청의 중복 차단, 재작업 2회 상한, 승인하지 않았거나 일치하지 않는 자료 및 잘못된 Gemini 응답의 차단을 검사합니다. [PM QA 통합 테스트](../../backend/tests/test_snapshot_qa_flow.py)

PC와 모바일에서는 QA를 요청한 부모 작업의 상세에서 스냅샷, 재작업 횟수, 판정 및 근거가 표시되는지 확인합니다. 재작업 승인과 최종 채택·거절은 확인 대화상자를 거쳐 처리하고, 확인 취소 시 요청이 전송되지 않는지와 결정 후 상태가 갱신되는지 확인합니다. 자료 승인 요청은 검증 환경의 합성 diff와 테스트 집계를 사용합니다. [API 요청 계약](../architecture/MULTI_RUNTIME_ARCHITECTURE.md#71-gemini-스냅샷-qa-계약)

### 구독형 런타임 연결 및 읽기 전용 통합 검증

`backend/`에서 아래 테스트를 실행합니다. 임시 SQLite와 런타임 YAML, 실제 FastAPI 라우트·통합 워커·두 루프백 실행기를 사용합니다. 공식 App Server RPC와 Antigravity CLI 응답은 대역으로 제공합니다. [P4-07 통합 테스트](../../backend/tests/test_subscription_connection_flow.py)

```sh
uv run --no-sync python -B -m unittest discover -s tests -p test_subscription_connection_flow.py -v
```

| 시나리오 | 확인 결과 |
| --- | --- |
| Codex 등록·로그인 | 공식 승인 주소 반환, 동의 거절·취소·만료 후 재로그인, 로그아웃·등록 해제 반영 |
| Codex 읽기 전용 경계 | 워커에서 비용 차단 확인 필요 표시와 실행 요청 0회, 별도 무과금 모드에서 고정 파일 읽기 성공, 다른 지시 및 재실행 차단 |
| Antigravity 등록·로그인·재시작 | 공식 CLI 로그인 상태 조회, 이전 플랜 확인 폐기, 운영자 확인으로 재시작한 뒤 모델·강도 저장과 프로젝트 자동 선택 샘플 1건 완료 |
| Antigravity 취소·소진 | 동일 실행 시도의 취소·종료만 허용. 공급자 소진을 작업 실패와 프로필에 반영하고 다음 시도에서 추론과 API 대체 호출 차단 |

PC와 모바일에서는 **모델 설정 → 런타임 → 구독 실행기**에서 등록, 로그인 안내 또는 공식 동의, 결과 확인, 연결 해제를 확인합니다. 명령 화면에서 승인된 프로젝트의 읽기 자동 선택 규칙, 준비되지 않은 실행기의 제출 차단, 작업 상세의 실패·소진 메시지를 확인합니다. 실계정과 격리 환경이 필요한 절차 및 현재 Codex 비용 차단 조건은 실행기 가이드를 따릅니다. [실계정 검증 경계](../../agent-server/README.md#통합-회귀와-실계정-확인-범위)

## 최근 로컬 실행 기록

R6-03 문서 정리 시 `ccd63c3` 기준 작업본을 검사했습니다. 기존 설치 환경을 사용했고, 백엔드 테스트는 격리 복사본에서, 프론트엔드 번들은 임시 출력 경로에서 실행했습니다.

| 범위 | 실행 명령 | 결과 |
| --- | --- | --- |
| 백엔드 | 기존 Python으로 `-B scripts/check_import_boundaries.py`, `-B -m unittest discover -s tests -v` | import 경계 102개 모듈, unittest 71개 통과 |
| 프론트엔드 import·API 로그 | `node scripts/check-import-boundaries.mjs`, `node --test tests/apiClientLogging.test.mjs` | import 경계 117개 모듈, 로그 테스트 2개 통과 |
| 프론트엔드 lint·타입·번들 | 설치된 `oxlint --format json`, `tsc -b --force`, `vite build --outDir <임시 경로>` | 린트 120개 파일 진단 0건, 타입 검사와 빌드 통과. Vite의 500 kB 초과 청크 경고 발생 |

이 기록의 범위는 로컬 자동 검사입니다. 원격 Actions와 브라우저·실서비스 조작은 이 단계에서 실행하지 않았습니다.

## 이전 실행 및 인수 기록

아래 수치와 시나리오 결과는 각 단계의 실행 기록입니다. 처음 문서에 수록된 명령과 결과는 당시 기준을 나타냅니다. 현재 PR의 결과는 Checks 탭과 해당 변경의 별도 수동 검증 기록에서 확인합니다.

### 1. 자동 검증 실행 결과

최초 UI/UX 개편 보고서에 기록된 결과입니다. 기준 커밋은 `9a51e75` (2026-12-13)입니다.

| 검증 항목 | 명령어 | 결과 |
|---|---|---|
| 프런트엔드 정적 린트 | `pnpm --dir frontend run lint` (`oxlint`) | 통과 (51 files, 0 warnings, 0 errors) |
| 프런트엔드 타입 검사 및 번들 빌드 | `pnpm --dir frontend run build` (`tsc -b && vite build`) | 통과 |
| 백엔드·에셋·좌석 동기화 회귀 테스트 | `uv run --directory backend python -m unittest discover -s tests -v` | 통과 (6/6 tests) |

### 2. 주요 시나리오 및 인수 기준(AT) 점검 결과

아래 상태는 최초 UI/UX 개편 보고서의 점검 기록입니다. 이후 단계의 재현 범위와 제한은 해당 단계 아래에 표시합니다.

| 시나리오 | 관련 기준 | 검증 내용 | 상태 |
|---|---|---|---|
| 로그인 / 온보딩 | AT-01 | 미인증 상태에서 오피스 미리보기 + GitHub 연결 온보딩 카드 표시, 인증 실패 시 재시도 및 로그아웃 후 상태 초기화 확인 | 확인 완료 |
| 픽셀 오피스 15석·에셋·상태 동기화 | AT-09 | 백엔드 `OFFICE_SEAT_IDS` 15석과 `createFurnitureLayout.ts` 15석 ID 1:1 일치, 12종 캐릭터(`char_0~11.png`) 및 커스텀 16px 소품/말풍선 61개 에셋 존재, SSE `running`/`queued`/`waiting_approval` 상태가 모니터·애니메이션·말풍선에 동기화됨 | 확인 완료 |
| 좌석 선택 → 명령 / PR 리뷰 접수 | AT-04, AT-10 | 캔버스 좌석 클릭 ↔ 선택 에이전트 컨텍스트 카드 양방향 동기화, `[에이전트 명령]` / `[GitHub PR 리뷰]` 탭 분리, A/B/C 권한 모드 설명형 선택기, PR 연속 접수 후 입력 초기화 확인 | 확인 완료 |
| 승인·요구사항 변경안 결정 UI | AT-06 | `ReviewPermissionPanel`·`ReviewChangePanel` 앰버 강조 결정 카드, 전·후 비교 2열 레이아웃, 승인(`success`)/거절(`danger`)/후속 선택 3종 위계 분리, 409/401 오류 피드백 확인 | 확인 완료 |
| 작업 결과 마크다운 / 원문 전환 & XSS 방어 | AT-14 | `react-markdown` + `remark-gfm` 읽기 모드 및 `[읽기 모드 \| 원문 보기]` 전환·원문 복사 확인, `rehype-raw`/`dangerouslySetInnerHTML` 미사용 및 `javascript:`·프로토콜 상대(`//`) URL 차단 보강 | 확인 완료 |
| SSE 재연결 재동기화 | AT-07, AT-09 | `useTaskEvents` `onopen` 시 `eventRevision` 자동 갱신으로 좌석 배정, Developer 상태, 작업 요약 카운트, 작업 목록, 열려 있는 상세 모달·PM 타임라인·리서치 회차 일괄 재동기화 확인 | 확인 완료 |
| 정기 리서치 & 모델 설정 | AT-03, AT-11 | 예약 등록 폼(`시작` vs `전달 목표` 실시간 미리보기)과 등록 목록 2열 분리, 전달 상태 배지·시도 이력 타임라인, `ModelSettings` 공급자 키 카드·역할별 주/예비 모델 및 4지표 동시 실행 한도 요약 확인, `window.confirm` 전면 제거(`ConfirmDialog` 통일) | 확인 완료 |
| 모바일 핀치 줌·화면 전환·접근성 | AT-10 | `< 48rem` 고정 하단 4탭 내비게이션(`MobileBottomNav`), 캐릭터 탭 시 `MobileSeatSheet` 퀵 액션, `touch-action` 및 `text-size-adjust` 기반 캔버스 줌/UI 텍스트 분리, 44px 이상 터치 타겟, `--text-subtle` WCAG AA(>= 4.67:1) 보정, 스킵 링크·`Escape` 닫기·`aria-live` 확인 | 확인 완료 |

#### 모델 설정 요청 회귀 검증 (R3-02)

모의 Fetch 응답과 훅 수명주기 테스트로 다음 항목을 확인했습니다.

- NVIDIA·OpenAI·Gemini·K-EXAONE 키 등록·삭제, 카탈로그 조회, 응답 테스트의 경로·메서드·요청 본문과 액션 헤더 비교
- 카탈로그 조회 오류와 재시도, 키 삭제 뒤 이전 카탈로그 응답 폐기, 교체된 요청의 완료 후 최신 요청의 로딩 표시 유지
- 역할 폼을 닫은 뒤 도착한 테스트 결과 폐기, 렌더링 전 연속 제출 시 저장 1회, 역할 저장 오류 표시 및 재시도, 주·예비 모델의 중복과 토큰 범위 검증

실제 공급자 호출 및 브라우저 조작은 이 검증에 포함하지 않았습니다.

#### 실행 한도 설정 회귀 검증 (R3-03)

[실행 한도 기능](../../frontend/src/features/settings/scheduler/)의 검증 유틸리티, API 요청, SSR 렌더링과 훅 수명주기 테스트 및 백엔드 `test_model_settings`로 다음 항목을 확인했습니다.

- 전역 한도(1 이상), 모델별 한도(0 이상, Gemini `models/` 정규화 및 중복 차단), 역할별 한도(0 ~ 배정 좌석 수 상한)의 경계값과 유효 적용 한도 계산 확인
- `PUT /api/model-settings/scheduler`(`X-Office-Action: scheduler-settings-update`)와 `PUT /api/model-settings/roles/{role_id}/parallel-limit`(`X-Office-Action: role-parallel-limit-update`)의 요청 본문·헤더 및 0 한도·좌석 상한 저장 후 재조회 일치
- 저장 실패 오류 표시 후 재시도, 렌더링 전 연속 제출 시 1회 요청 제한, 저장 중 탭 전환 후 재진입 시 갱신된 스냅샷 재표시 확인

실제 브라우저 조작은 이 검증에 포함하지 않았습니다.

#### 웹 검색 설정 회귀 검증 (R3-04)

[웹 검색 설정 기능](../../frontend/src/features/settings/web-search/)의 정책 검증, API 요청, SSR 렌더링과 훅 수명주기 테스트 및 백엔드 `test_web_search`로 다음 항목을 확인했습니다.

- 기본 검색(결과 수·제한 시간), 본문 추출(URL당 길이 ≤ 전체 총량 예산), 다회전 루프(최대 회전 수 ≤ 총 쿼리 상한·시간 예산), 역할별 기본 모드 범위 검증과 잘못된 예산 입력 시 저장 차단·`role="alert"` 표시 확인
- 공급자 키 등록(`PUT`)·삭제(`DELETE`)·테스트 검색(`POST`) 및 정책 저장(`PUT /api/search-settings/policy`)의 경로·본문·액션 헤더, 저장 오류 표시 후 재시도, 연속 중복 제출 1회 제한 및 스냅샷 갱신 확인
- `tasks/webSearchMode.ts`의 `useWebSearchDefaults`가 공용 검색 설정 조회 API를 통해 역할 기본값과 키 등록 여부를 동기화하는 동작과 기존 CSS 번들 일치 확인

실제 검색 공급자 호출 및 브라우저 조작은 이 검증에 포함하지 않았습니다.

#### 작업 상세·리뷰 동작 경계 회귀 검증 (R3-06)

[작업 상세 검증](../../frontend/src/features/tasks/taskDetailValidation.ts), [상세 조회 훅](../../frontend/src/features/tasks/useTaskDetail.ts), SSR 렌더링과 정적 순환 참조 검사로 다음 항목을 확인했습니다.

- 4종 작업 유형(`command` 직접·PM 계획, `research`, `review` 및 `task_kind` 누락 레거시 PR 리뷰, 일반 `task`)의 스키마 검증, 제목 도출, 검색 trace 요약 및 결과 마크다운·출처 렌더링 확인
- 일반·리서치 작업에서는 PR 게시 카드를 숨기고 완료된 PR·레거시 리뷰에서만 게시 동작 표시, 수동 게시 후 즉시 반영, 권한·변경안 결정 후 재조회, SSE 리비전 재조회 및 모달 재진입 시 초기 상태 복원 확인
- `features/tasks/`와 `features/reviews/` 간 순환 import 0건 및 기존 CSS 번들 일치 확인

실제 GitHub 게시 호출 및 브라우저 조작은 이 검증에 포함하지 않았습니다.

#### 정기 리서치 폼·회차 동기화 회귀 검증 (R3-07)

[예약 API](../../frontend/src/features/research/researchScheduleApi.ts), [시각 포맷 유틸리티](../../frontend/src/features/research/researchTimeFormat.ts)와 3종 상태 훅([등록 폼](../../frontend/src/features/research/useResearchScheduleForm.ts)·[예약 목록](../../frontend/src/features/research/useResearchScheduleList.ts)·[회차 타임라인](../../frontend/src/features/research/useResearchRunTimeline.ts)) 테스트로 다음 항목을 확인했습니다.

- 전달 목표(`deliver_by`)의 전날 경계(`00:15` − 30분 → `전날 23:45`)·무효 입력 차단, UTC 오프셋 및 현지 시각 포맷, 페이지네이션(`limit=21&offset=...`)과 회차 경로 빌더 확인
- 모드 C 자율형 확인 체크 가드, 등록 실패 시 입력 보존·재시도·연속 중복 제출 차단·언마운트 요청 취소, 일시 중지/재개(`PATCH`)·삭제(`DELETE` 및 펼침 접힘) 동기화 확인
- 회차 조회 오류 후 수동 새로고침 복구, SSE `eventRevision` 증가 시 회차 재조회, 60초 주기 타이머 등록 및 언마운트 정리 확인

실제 백엔드 서버 연동 및 브라우저 조작은 이 검증에 포함하지 않았습니다.

#### 오피스 좌석 조회 및 장면 연결 회귀 검증 (R4-01)

R3 병합 기준과 R4-01 변경본을 모의 EventSource, Fetch 및 장면 제어 객체로 비교했습니다.

- 최초 SSE 연결·스냅샷 및 연속 이벤트의 조회 병합, 연결 오류 후 재연결, 로컬 작업 등록 시 작업 요약 재조회 확인
- 좌석 조회 실패 시 마지막 배치 유지와 재시도, 리비전 변경·장면 교체·로그아웃 후 이전 응답 폐기 확인
- 실행 중 임대의 역할·외형 반영, 승인 대기 역할 표시, 배정이 해제된 좌석의 선택 초기화 및 미리보기 복원 확인

실제 브라우저의 WebGL 렌더링과 운영 SSE 연결은 이 검증에 포함하지 않았습니다.

#### Pixi 뷰포트 수명주기 회귀 검증 (R4-04)

로컬 헤드리스 Edge의 WebGL 장면에서 기준과 변경본을 비교했습니다. [캔버스 마운트 범위](../../frontend/src/features/office/mountOfficeCanvas.ts)가 렌더러의 준비·해제를 맡으며, [장면 생성](../../frontend/src/engine/world/createOfficeLayout.ts)은 취소 시 장면 전용 컨테이너·텍스처를 정리합니다. 마운트 간에 공유하는 에셋 텍스처는 유지합니다.

- 렌더러 초기화 중 해제와 에셋 지연 중 재마운트, 에셋 오류 후 재마운트를 재현했습니다. 기존의 해제된 Ticker 접근은 1건, 변경본은 0건이었습니다.
- 탭 숨김·복원과 너비 720px에서 390px로 변경 시 캔버스는 하나였고 내부 해상도는 576×448로 유지됐습니다. 휠 한 번은 112%, 터치 핀치는 150%였으며 HUD 초기화와 Escape 범례 닫기도 확인했습니다.
- [입력 바인딩](../../frontend/src/features/office/bindOfficeViewport.ts)은 마운트당 6개, 해제 후 0개였습니다. 캔버스가 붙어 있는 상태에서 뷰포트를 해제했을 때 활성 포인터 캡처도 해제됐습니다. 장면 제거 뒤 활성 렌더러·캔버스·공유 텍스처 파괴가 각각 0건임을 확인했습니다.

터치 검증에는 브라우저 터치 에뮬레이션을 사용했습니다. 물리 모바일 기기 조작은 별도 검증 범위입니다.

### 3. 회귀 검증 중 발견 및 반영한 수정 사항

1. **`TaskResultViewer.tsx` 프로토콜 상대 URL(`//...`) 차단 보강**: `sanitizeUrl`에서 `/`로 시작하는 상대 경로 허용 시 `//evil.example` 형태의 프로토콜 상대 외부 이동이 통과할 수 있던 엣지 케이스를 `!trimmed.startsWith('//')` 조건으로 차단했습니다.
2. **자동 회귀 테스트 추가 (`backend/tests/test_ui_ux_regression.py`)**: 15석 좌석 ID 일치, `config/agents.example.yaml` 12종 외형 검증, 참조 PNG 에셋 전수 확인, `TaskSummary` 4종 유형 추출, 프런트엔드 보안·다이얼로그 위생(`window.confirm`/`dangerouslySetInnerHTML`/`rehype-raw` 금지)을 반복 검증할 수 있게 구성했습니다.

### 4. 권한 모듈 이전의 백엔드 회귀 검증

AT-06의 권한 결정과 변경안 후속 선택은 기존 작업 API를 사용합니다. [권한 모듈](../../backend/app/modules/permissions/) 이전은 A/B/C 판정, 승인·거절, 후속 선택 3종, 상태 이력과 SSE 순서를 합성 SQLite 및 ASGI 요청으로 비교하는 범위입니다.

#### R5-02 권한 결정 롤백과 API 오류 로그 검증

- [백엔드 운영 로그 테스트](../../backend/tests/test_operational_logging.py)는 임시 SQLite에서 권한 승인 중 마지막 상태 이력 저장 실패를 재현합니다. 권한 요청·작업 상태·임시 권한 발급이 함께 롤백되는지 확인합니다. 같은 요청을 재시도하면 HTTP 204가 반환되고 승인 이벤트가 한 번 기록됩니다. 중복 결정은 HTTP 409로 처리합니다.
- [프론트엔드 API 오류 로그 테스트](../../frontend/tests/apiClientLogging.test.mjs)는 모의 HTTP 503과 네트워크 오류에서 상태·오류 종류를 기록하면서 인증 헤더, 요청 본문, URL 쿼리·해시, 응답·예외 원문을 콘솔에서 제외하는지 확인합니다. 취소된 요청의 오류 로그도 검사합니다.

백엔드 운영 로그 테스트는 전체 unittest에 포함됩니다. 프론트엔드 로그 테스트의 재현 명령은 [현행 검증 방법](#현행-검증-방법)에 있습니다.

### 로컬 기준선과 CI 구성 단계

| 기록 | 기준 | 실제 실행 결과 |
| --- | --- | --- |
| R0-02 실행 기준선 | `0d8602d` | 임시 SQLite를 사용한 백엔드 unittest 64개 통과. 설치된 Oxlint로 79개 파일 진단 0건, TypeScript 검사 및 Vite 빌드 통과. 당시 pnpm 실행은 레지스트리 DNS 오류로 종료돼 로컬 바이너리로 각 단계를 실행 |
| R0-03 계약 기준선 | `0d8602d` | OpenAPI 36개 경로·41개 HTTP 작업과 인프로세스 인증·SSE, 좌석·설정·Compose 계약 대조. 이 기준선의 브라우저 조작과 운영 연동은 별도 |
| R5-03 CI 구성 | `621a5e3`에 반영된 로컬 검증 | 백엔드 unittest 71개, 프론트엔드 API 로그 2개, lint·타입 검사·빌드 통과. 경계 검사에서 정상 코드와 위반 입력의 종료 코드를 확인. 원격 Actions 실행과 브라우저 조작은 이 결과에 포함되지 않음 |
