# Pixel Agent Office 디자인 시스템 및 16px 픽셀 에셋 규격

Pixel Agent Office의 웹 UI 시각 언어(`Cozy 16-bit Dark Studio`)와 15석 픽셀 오피스 캔버스의 16px 에셋 활용·보강 규격을 정의합니다. 이후 스타일 토큰(`frontend/src/index.css`), 공통 UI 컴포넌트, PixiJS 캔버스 연출, 추가 제작 픽셀 소품의 기준 문서로 사용합니다.

## 1. 디자인 컨셉

- **무드 (`Cozy 16-bit Dark Studio`)**: 장시간 열어 두는 셀프호스팅 개발자 도구에 맞춰 눈의 피로가 적은 다크 네이비 스튜디오 배경을 사용하고, 따뜻한 우드·틸·슬레이트 톤의 16비트 픽셀 오피스 캔버스가 화면의 중심이 되도록 대비를 구성합니다.
- **절제된 픽셀 디테일**: 로고 타이틀, 상태 배지, 모서리 베벨·하드 그림자, 선택 프레임, 캔버스 HUD에만 16비트 픽셀 스타일을 적용합니다. 명령 입력·작업 목록·승인 사유·마크다운 보고서 본문은 가독성 높은 산세리프·모노스페이스를 사용합니다.
- **높은 상태 판별력**: 실행 중(에메랄드), 승인·결정 대기(앰버), 선택·활성(스카이 시안), 실패·거절(코랄 레드), 대기·비활성(슬레이트)을 UI와 오피스 캔버스 양쪽에서 동일한 색상 의미로 통일합니다.

## 2. 컬러 시스템 (브랜드 팔레트 & CSS Custom Properties 기준)

**Deep Slate Blue(`#345B78`)**를 변경하지 않는 브랜드 기준값(Signature)으로 삼고, 브랜드 스케일(`--brand-50` ~ `--brand-950`)과 `Midnight Slate(#1C2C3A)`, `Muted Teal(#6C9FA5)`, `Soft Slate Blue(#8FB5D0)`, `Deep Night(#121A22)`를 전역 스타일 토큰(`frontend/src/styles/tokens.css`)에 매핑합니다.

### 2.1. 브랜드 기준 컬러 및 스케일

| 이름 / 스케일 | 토큰 | 값 | 역할 |
| --- | --- | --- | --- |
| **Deep Slate Blue** | `--brand-700` / `--accent-signature` | `#345B78` | Signature · 브랜드 대표 색상 (불변 기준) |
| **Midnight Slate** | `--color-midnight-slate` / `--bg-surface` | `#1C2C3A` | Secondary · 기본 패널 표면 |
| **Muted Teal** | `--color-muted-teal` / `--accent-creative` | `#6C9FA5` | Accent · 창의성 보조 강조 |
| **Soft Slate Blue** | `--brand-400` / `--accent-primary` | `#8FB5D0` | Adaptive · 다크 테마 주요 강조·선택·포커스 |
| **Deep Night** | `--color-deep-night` / `--bg-canvas` | `#121A22` | Dark Base · 최하단 캔버스 배경 |
| **Brand 50 ~ 300** | `--brand-50` ~ `--brand-300` | `#F3F7FA`, `#EAF1F5`, `#D1E1EB`, `#B4CCDD` | 본문·보조 텍스트, 밝은 틴트 |
| **Brand 500 ~ 600** | `--brand-500`, `--brand-600` | `#648DAA`, `#497491` | 강한 테두리, 호버 강조 |
| **Brand 800 ~ 950** | `--brand-800`, `--brand-900`, `--brand-950` | `#26465F`, `#20374A`, `#142430` | 활성·호버·오목한 배경 깊이 단계 |

### 2.2. 표면(Surface)과 경계선

| 토큰 | 값 | 용도 |
| --- | --- | --- |
| `--bg-canvas` | `#121A22` | 최하단 페이지 배경 및 캔버스 외부 여백 (`Deep Night`) |
| `--bg-surface` | `#1C2C3A` | 기본 패널·사이드 도크·상단 HUD 배경 (`Midnight Slate`) |
| `--bg-surface-recessed` | `#142430` | 헤더 바, 필드셋, 오목한 서브 카드 배경 (`Brand 950`) |
| `--bg-elevated` | `#20374A` | 버튼, 활성 탭, 카드 기본 표면 (`Brand 900`) |
| `--bg-elevated-hover` | `#26465F` | 버튼·카드 호버 배경 (`Brand 800`) |
| `--bg-input` | `#0E161E` | 입력창, 셀렉트, 코드 블록 내부 배경 |
| `--bg-overlay` | `rgb(18 26 34 / 82%)` | 모달 백드롭 및 캔버스 플로팅 HUD 반투명 배경 |
| `--border-subtle` | `#263A4D` | 패널 내부 구분선, 서브 카드 기본 테두리 |
| `--border-default` | `#345B78` | 패널 외곽선, 입력 필드·버튼 기본 테두리 (`Deep Slate Blue`) |
| `--border-strong` | `#648DAA` | 호버 테두리, 베벨 강조 (`Brand 500`) |
| `--border-highlight` | `#8FB5D0` | 활성 탭, 좌석 선택 링, 포커스 링 (`Soft Slate Blue`) |

### 2.3. 텍스트와 명도 대비

다크 표면(`#121A22`, `#1C2C3A`)에서 WCAG AA(본문 4.5:1 이상, 큰 텍스트/UI 요소 3:1 이상)를 충족하도록 제한합니다.

| 토큰 | 값 | 용도 |
| --- | --- | --- |
| `--text-primary` | `#F3F7FA` | 제목, 본문, 주요 버튼 텍스트 (`Brand 50`) |
| `--text-secondary` | `#D1E1EB` | 라벨, 메타 설명, 보조 안내 문구 (`Brand 200`) |
| `--text-muted` | `#8FB5D0` | 보조 시각, 메타 키, 강조 보조 텍스트 (`Soft Slate Blue`) |
| `--text-subtle` | `#648DAA` | 플레이스홀더, 비활성 보조 텍스트 (`Brand 500`) |
| `--text-inverse` | `#121A22` | 밝은 강조 배지·버튼 내부 텍스트 (`Deep Night`) |

### 2.4. 시맨틱·상태 컬러 (UI 및 캔버스 공용)

| 의미 | CSS 토큰 | 기본 Hex | Pixi Hex | 배경 틴트 토큰 | 적용 상태 |
| --- | --- | --- | --- | --- | --- |
| **브랜드 시그니처** | `--accent-signature` | `#345B78` | `0x345b78` | `rgb(52 91 120 / 34%)` | 주요 제출 버튼, 활성 필터·탭, 대표 프레임 |
| **선택 / 다크 강조** | `--accent-primary` | `#8FB5D0` | `0x8fb5d0` | `rgb(143 181 208 / 18%)` | 좌석 선택 링, 포커스 링, 링크, 활성 테두리 |
| **창의성 보조 강조** | `--accent-creative` | `#6C9FA5` | `0x6c9fa5` | `rgb(108 159 165 / 20%)` | 보조 포인트, 체크박스, 리서치·보조 하이라이트 |
| **실행 / 성공 / 라이브** | `--status-success` | `#4ADE80` | `0x4ade80` | `rgb(74 222 128 / 14%)` | `running`, `completed`, `on_time`, SSE `connected`, 승인 버튼 |
| **승인 대기 / 주의** | `--status-warning` | `#F59E0B` | `0xf59e0b` | `rgb(245 158 11 / 15%)` | `waiting_approval`, `waiting_change_*`, `queued`, `late`, 권한 모드 `C` |
| **실패 / 오류 / 위험** | `--status-danger` | `#F87171` | `0xf87171` | `rgb(248 113 113 / 15%)` | `failed`, `blocked`, `overdue`, `undelivered`, SSE `disconnected`, 삭제·거절 |
| **중립 / 대기** | `--status-neutral` | `#8FB5D0` | `0x8fb5d0` | `rgb(143 181 208 / 14%)` | `idle`, `cancelled`, `planning`, `waiting_children`, `waiting_dependencies` |

### 2.5. 역할(Role) 식별 태그 팔레트

작업 목록 카드, 선택 에이전트 카드, 오피스 툴팁에서 역할을 빠르게 구분하기 위한 보조 색상입니다.

| 역할 (`role_id`) | 강조색 | 용도 |
| --- | --- | --- |
| `pm` | `#C084FC` (퍼플) | PM 자동 계획 및 오케스트레이션 |
| `developer` | `#8FB5D0` (`Soft Slate Blue`) | 코드 분석·PR 리뷰·구현 |
| `researcher` | `#6C9FA5` (`Muted Teal`) | 기술·보안 리서치 및 정기 조사 |
| `planner` | `#93A8E8` (소프트 인디고) | 요구사항 명세 및 설계 |
| `qa` | `#F2A65A` (웜 앰버) | 검증 및 회귀 확인 |
| `editor` | `#E68AB8` (소프트 로즈) | 보고서·알림 정리 |

## 3. 타이포그래피와 픽셀 프레임 규칙

### 3.1. 서체 체계

외부 CDN 장애나 폐쇄망 셀프호스팅 환경에서도 깨지지 않도록 로컬/시스템 폰트 폴백을 기본으로 두고, 픽셀 포인트 폰트는 선택적 웹폰트 또는 선명한 모노스페이스 폴백을 사용합니다.

| 역할 | 토큰 | 권장 스택 | 사용 위치 |
| --- | --- | --- | --- |
| **본문 산세리프** | `--font-sans` | `'Pretendard Variable', 'Pretendard', system-ui, -apple-system, 'Segoe UI', sans-serif` | UI 라벨, 폼, 카드, 마크다운 본문 |
| **코드·ID·지표** | `--font-mono` | `'JetBrains Mono', ui-monospace, 'Cascadia Code', Consolas, monospace` | 작업 ID, 도구 행동, 모델 ID, 마크다운 코드 블록, 배율·카운터 |
| **픽셀 포인트** | `--font-pixel` | `'Silkscreen', 'DungGeunMo', var(--font-mono)` | 상단 브랜드 타이틀, 픽셀 배지·HUD 태그(짧은 영문/숫자 중심) |

### 3.2. 타입 스케일과 간격

- **기본 크기**: `14px` (`0.875rem`, 줄간격 `1.55`) — 데스크톱 정보 밀도와 가독성 균형. 모바일 입력 필드(`input`, `select`, `textarea`)는 iOS 자동 확대 방지를 위해 `16px` (`1rem`) 유지.
- **제목 단계**: 앱 타이틀 `1.125rem`(픽셀 포인트), 섹션 제목 `0.9375rem`~`1rem` (SemiBold), 카드 소제목 `0.875rem` (SemiBold), 보조 메타 `0.75rem`~`0.8125rem`.
- **간격 단위**: 4px 배수(`--space-1: 4px`, `--space-2: 8px`, `--space-3: 12px`, `--space-4: 16px`, `--space-5: 20px`, `--space-6: 24px`).

### 3.3. 픽셀 보더·섀도우·상호작용 규칙

- **각진 픽셀 느낌**: 과도한 둥근 모서리나 흐린 글래스모피즘 대신 `border-radius: 2px`~`4px`와 `2px solid` 테두리, 하드 픽셀 그림자(`box-shadow: 0 2px 0 0 #070c17` 또는 내부 상단 `1px` 베벨 하이라이트)를 사용합니다.
- **버튼 누름 피드백**: `:active` 시 `translateY(1px)`와 하단 그림자 축소로 아케이드 버튼 감각을 제공합니다.
- **포커스 링**: `:focus-visible`에 `outline: 2px solid var(--accent-primary); outline-offset: 2px;`를 일관 적용합니다.
- **모션 절제**: `prefers-reduced-motion: reduce` 환경에서는 깜빡임·펄스·전환 애니메이션을 비활성화합니다.

## 4. 공통 UI 컴포넌트 규격

| 컴포넌트 | 변형(Variant) 및 규칙 |
| --- | --- |
| **Button** | `primary`(스카이/에메랄드 강조), `secondary`(다크 패널), `ghost`(보조), `danger`(코랄 경고). 모바일 최소 높이 `44px`. |
| **Badge / Pill** | 4px 이하 각진 모서리, 왼쪽 6px 픽셀 도트(선택), 시맨틱 틴트 배경 + 1px 테두리. |
| **Panel / Card** | `--bg-surface` 배경, `2px solid --border-default`, 헤더 영역과 본문 영역을 `--border-subtle`로 구분. |
| **Tabs / SegmentedControl** | `[에이전트 명령 | PR 리뷰]`, `[읽기 모드 | 원문 보기]`, `[A | B | C]` 권한 선택에 공용 적용. |
| **AlertBanner** | `info` / `warning` / `danger` / `success`, 좌측 4px 강조 바, `role="status"` 또는 `role="alert"` 명시. |
| **ConfirmDialog** | `<dialog>` 기반으로 `window.confirm`을 대체(예약 삭제, API 키 삭제 등). ESC 닫기와 포커스 복원 필수. |

## 5. 16px 픽셀 오피스 에셋 활용 및 보강 규격

### 5.1. 맵·그리드·레이어 기준

- **캔버스 크기**: `576 × 448` px (`36 × 28` 타일, 기본 타일 단위 `16 × 16` px). 기존 `720 × 640` 대비 공백을 줄이고 캐릭터·가구의 화면 시인성을 높인 컴팩트 와이드스크린 비율입니다. 모든 텍스처에 `scaleMode = 'nearest'`와 CSS `image-rendering: pixelated`를 적용합니다.
- **15석 고정 맵 유지**: 중앙 아래 6석(`office-lower-row-1~3-left/right`), 중앙 위 5석(`office-upper-row-1~2-left/right`, `office-upper-top-center`), 프로젝트실 4석(`project-room-top/bottom-left/right`).
- **공간 구획 및 바닥 틴트**:
  - 공용 중앙 사무실 (`160..416, 28..362`, `floor_6.png`, `0xbc956f`)
  - 대표실 (`16..160, 28..208`, `floor_6.png`, `0xb68564`)
  - 프로젝트실 (`16..160, 208..436`, `floor_3.png`, `0x8caba8`)
  - 회의실 (`416..560, 28..232`, `floor_0.png`, `0x6f97ad`)
  - 탕비실 (`416..560, 232..436`, `floor_3.png`, `0xc2b692`)
  - 쇼룸 / 라운지 (`160..416, 362..436`, `floor_7.png`, `0x82949d`)
- **렌더링 레이어 순서(아래 → 위)**:
  1. 공용 바닥(`floor`) 및 방별 바닥(`roomFloors`)
  2. 카펫과 문지방(`carpets`)
  3. 벽 그림자(`wallShadows`)
  4. 업무 가구·좌석·착석 캐릭터(`furniture`)와 바닥 소품·펫(`floorProps`)
  5. 벽면(`wallFaces`, `wallEdges`) 및 벽 부착 소품(`wallDecor`)
  6. 이동 중인 캐릭터(`movingCharacters`)
  7. 좌석 상태 말풍선과 선택·호버 프레임

- **좌석 상태 표시**: [좌석 시각 처리](../frontend/src/engine/world/officeSeatVisuals.ts)는 실행 중인 좌석에 모니터 프레임 또는 후면 화면 빛과 실행 말풍선을 표시합니다. 대기·승인 대기에는 같은 말풍선 아이콘을 사용하며, 승인 대기에만 상하 움직임을 적용합니다. 실패는 실패 아이콘, 유휴 좌석은 아이콘을 숨깁니다.
- **오피스 감소 모션**: 감소 모션에서는 자동 착석 애니메이션과 승인 대기 말풍선의 움직임을 멈춥니다. 사용자가 시작한 대표실 왕복 시연은 기존 경로와 속도로 실행됩니다.

- **배치와 충돌 정의**: [업무 좌석·회의 테이블 배치](../frontend/src/engine/world/officeFurniturePlacements.ts)와 [러그·방 소품 배치](../frontend/src/engine/world/officeDecorPlacements.ts)는 Pixi 객체 생성 전에 좌표·레이어·충돌 범위를 정의합니다. 문지방은 충돌을 등록하지 않으며, PM 좌석은 캐릭터가 현재 위치에서 이동을 시작할 수 있도록 책상 충돌 목록에서 제외합니다. [방 바닥·벽 생성](../frontend/src/engine/world/createOfficeStructure.ts)과 [장면 조립](../frontend/src/engine/world/createOfficeLayout.ts)은 기존 렌더링 및 충돌 여백 적용 순서를 유지합니다.

### 5.2. 보유 MIT/CC0 에셋 활용 목록 (`frontend/public/assets`)

장면에 사용된 기존 PNG의 출처와 이용 조건은 [에셋 라이선스](../frontend/public/assets/LICENSE)에 기록되어 있습니다.

| 카테고리 | 파일 및 실제 픽셀 크기 | 배치 대상 공간 |
| --- | --- | --- |
| **카펫** | `carpets/carpet_0~2.png` (`64×64`) | 대표실, 쇼룸, 프로젝트실 포인트 |
| **대표실 가구** | `DESK_FRONT`(`48×32`), `SOFA_FRONT`/`SIDE`(`32×16`/`16×32`), `COFFEE_TABLE`(`32×32`), `DOUBLE_BOOKSHELF`(`32×32`), `LARGE_PAINTING`(`32×32`) | 대표실(`16..228, 20..381`) |
| **회의실 가구** | `WHITEBOARD`(`32×32`), `CLOCK`(`16×32`), `LARGE_PLANT`(`32×48`) | 회의실(`479..704, 20..344`) |
| **탕비실 가구** | `COFFEE`(`16×16`), `POT`(`16×16`), `SMALL_TABLE_FRONT`/`SIDE`(`32×32`/`16×48`), `WOODEN_BENCH`(`16×16`), `CUSHIONED_BENCH`(`16×16`), `BIN`(`16×16`) | 탕비실(`479..704, 344..628`) |
| **쇼룸·전역 장식** | `BOOKSHELF`(`32×16`), `TABLE_FRONT`(`48×64`), `SMALL_PAINTING`/`2`(`16×32`), `PLANT`/`PLANT_2`/`CACTUS`/`HANGING_PLANT`(`16×32`) | 쇼룸, 중앙 벽면·모서리 |
| **모니터 상태** | `PC_FRONT_OFF`, `PC_FRONT_ON_1~3`, `PC_SIDE`, `PC_BACK` (`16×32`) | 15석 책상(실행 중 애니메이션 전환) |
| **펫** | `pets/claudio/pet.png`, `pets/gitcat/pet.png` (`96×96`) | 쇼룸 또는 탕비실 장식(충돌 제외) |

### 5.3. 캐릭터 스프라이트 시트 및 애니메이션 규격

기존 `characters/char_0.png`~`char_5.png`의 실제 크기(`112 × 96` px)는 **7열 × 3행, 프레임당 `16 × 32` px**입니다.

| 행 (`y`) | 방향 | 열 인덱스 | 동작 용도 |
| --- | --- | --- | --- |
| `0` | `down` | `0, 1, 2` | 걷기 사이클(`[0, 1, 2, 1]`), `1`은 기본 정지(idle) |
| `32` | `up` | `3, 4` | **타이핑 애니메이션** (Developer·Editor·PM 실행 중) |
| `64` | `right` (`left`는 좌우 반전) | `5, 6` | **문서·책 읽기 애니메이션** (Researcher·Planner·QA 실행 중) |

- **팔레트 변형 확장 규칙**: 15석 캐릭터 개성을 넓히기 위해 추가하는 변형 시트(`char_6.png`~`char_11.png`)는 기존 `char_0~5.png`와 **동일한 `112 × 96` px 프레임 배치와 1px 어두운 외곽선(`#1a1c2c` 계열)**을 유지하고, 헤어·상의·하의 색상만 조화로운 팔레트로 치환해 프레임 흔들림을 0으로 유지합니다.
- **발 기준 좌표(충돌 검사)**: `16 × 32` 스프라이트 좌상단 기준 `(x + 8, y + 30)`을 발 중앙점으로 사용하며, 새 변형 시트도 동일하게 맞춥니다.

### 5.4. 16px 규격 보강 픽셀 소품 제작 기준

보유 에셋에 없어 직접 제작할 소품은 `frontend/public/assets/custom/` 아래에 배치하고 다음 규격을 따릅니다.

| 제작 소품 | 권장 크기 (px) | 배치 위치 | 디자인 제약 |
| --- | --- | --- | --- |
| **상단 벽 창문 (`window_wide.png`)** | `48 × 16` | 위쪽 외벽(`y = 4`, 중앙·회의실) | 기존 벽 틴트(`#6e8395`, `#adbdc8`, `#354855`)와 어울리는 다크 스카이 유리 + 1px 창틀 |
| **출입구 문틀 (`door_frame_v.png` 등)** | `16 × 32` / `32 × 16` | 방별 출입구 개구부 | 통로 A* 이동을 막지 않도록 시각 장식 레이어로만 배치 |
| **탕비실 싱크대·카운터 (`pantry_counter.png`)** | `48 × 32` | 탕비실 북쪽/동쪽 벽면 | 기존 `DESK`/`COFFEE`의 우드·스테인리스 톤과 명도 일치 |
| **정수기 (`water_cooler.png`)** | `16 × 32` | 탕비실 또는 쇼룸 입구 | 16px 폭, 상단 하늘색 물통 + 하단 밝은 회색 본체 |
| **책상 소품 (`desk_clutter_1~2.png`)** | `16 × 16` | 업무 책상 빈 코너(선택 배치) | 서류 묶음, 머그컵 등 1~2px 소품, 모니터·캐릭터 가림 금지 |
| **상태 말풍선 아이콘 (`status_running.png`, `status_approval.png`, `status_failed.png`, `status_done.png`)** | `16 × 16` | 캐릭터 머리 위 오버레이 | 시맨틱 컬러(`#4ade80`, `#f59e0b`, `#f87171`, `#38bdf8`) + 어두운 1px 픽셀 외곽선 |

### 5.5. 라이선스 및 향후 확장 기준

- 기존 외부 에셋 라이선스(`frontend/public/assets/LICENSE`)는 그대로 유지하고, 프로젝트에서 직접 제작한 `custom/` 에셋 및 팔레트 변형 시트의 출처·라이선스 구분을 `LICENSE` 또는 문서에 함께 기록합니다.
- 추후 32×32 고밀도 에셋 팩으로 교체할 때를 대비해 캔버스 배치 로직은 **논리 좌석 ID(`seat_id`)와 에셋 메타(크기·앵커)를 분리**하는 구조를 유지합니다.
