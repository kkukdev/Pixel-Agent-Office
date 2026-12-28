# Pixel Agent Office 디자인 시스템 및 16px 픽셀 에셋 규격

Pixel Agent Office의 웹 UI 시각 언어(`Cozy 16-bit Dark Studio`)와 15석 오피스의 16px 에셋 규격을 정의합니다. [전역 스타일 진입점](../../frontend/src/index.css)은 [디자인 토큰](../../frontend/src/styles/tokens.css), [기본 스타일](../../frontend/src/styles/base.css), [폼 조작 요소](../../frontend/src/styles/controls.css)를 불러옵니다.

## 1. 디자인 컨셉

- **무드 (`Cozy 16-bit Dark Studio`)**: 장시간 열어 두는 셀프호스팅 개발자 도구에 맞춰 눈의 피로가 적은 다크 네이비 스튜디오 배경을 사용하고, 따뜻한 우드·틸·슬레이트 톤의 16비트 픽셀 오피스 캔버스가 화면의 중심이 되도록 대비를 구성합니다.
- **절제된 픽셀 디테일**: 로고 타이틀, 상태 배지, 모서리 베벨·하드 그림자, 선택 프레임, 캔버스 HUD에만 16비트 픽셀 스타일을 적용합니다. 명령 입력·작업 목록·승인 사유·마크다운 보고서 본문은 가독성 높은 산세리프·모노스페이스를 사용합니다.
- **높은 상태 판별력**: 실행 중(에메랄드), 승인·결정 대기(앰버), 선택·활성(스카이 시안), 실패·거절(코랄 레드), 비활성(슬레이트)을 구분합니다. UI 배지와 오피스 아이콘에서 색상과 상태 라벨을 함께 사용합니다.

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

다크 표면(`#121A22`, `#1C2C3A`)에서 본문 4.5:1 이상, 큰 텍스트와 주요 비텍스트 표시 3:1 이상을 대비 목표로 삼습니다.

| 토큰 | 값 | 용도 |
| --- | --- | --- |
| `--text-primary` | `#F3F7FA` | 제목, 본문, 주요 버튼 텍스트 (`Brand 50`) |
| `--text-secondary` | `#D1E1EB` | 라벨, 메타 설명, 보조 안내 문구 (`Brand 200`) |
| `--text-muted` | `#8FB5D0` | 보조 시각, 메타 키, 강조 보조 텍스트 (`Soft Slate Blue`) |
| `--text-subtle` | `#7FA4BF` | 플레이스홀더와 낮은 강조도의 보조 텍스트 |
| `--text-inverse` | `#121A22` | 밝은 강조 배지·버튼 내부 텍스트 (`Deep Night`) |

### 2.4. 강조와 상태 배지

| 의미 | CSS 토큰 | 기본값 | 배경 틴트 | 대표 적용 |
| --- | --- | --- | --- | --- |
| 브랜드 시그니처 | `--accent-signature` | `#345B78` | `--accent-signature-soft` | 기본 강조 버튼 |
| 선택·포커스 | `--accent-primary` | `#8FB5D0` | `--accent-primary-soft` | 활성 테두리, 포커스 링, 링크 |
| 보조 강조 | `--accent-creative` | `#6C9FA5` | `--accent-creative-soft` | 계획·하위/선행 작업 대기, 검색 조사 배지 |
| 실행·성공 | `--status-success` | `#4ADE80` | `--status-success-bg` | `running`, `completed`, SSE 연결 |
| 경고·결정 대기 | `--status-warning` | `#F59E0B` | `--status-warning-bg` | `queued`, `waiting_approval`, `waiting_change_*`, `waiting_retry`, SSE 재연결 |
| 실패·차단 | `--status-danger` | `#F87171` | `--status-danger-bg` | `failed`, `blocked`, SSE 끊김, 삭제·거절 |
| 중립 | `--status-neutral` | `#8FB5D0` | `--status-neutral-bg` | `cancelled` 등 중립 상태와 유휴 좌석 라벨 |

작업 상태의 UI 배지 톤은 [상태 매핑](../../frontend/src/shared/ui/statusTone.ts)을 따릅니다. 오피스에서는 [좌석 시각 처리](../../frontend/src/engine/world/officeSeatVisuals.ts)에서 Pixi 프레임과 상태 아이콘을 따로 적용합니다.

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

CSS 서체 스택은 환경에 설치된 서체를 우선하고 시스템 서체로 폴백합니다. 픽셀 포인트 서체를 사용할 수 없으면 모노스페이스 스택을 적용합니다.

| 역할 | 토큰 | 적용 스택 | 사용 위치 |
| --- | --- | --- | --- |
| **본문 산세리프** | `--font-sans` | `'Pretendard Variable', 'Pretendard', system-ui, -apple-system, 'Segoe UI', Roboto, 'Noto Sans KR', sans-serif` | UI 라벨, 폼, 카드, 마크다운 본문 |
| **코드·ID·지표** | `--font-mono` | `'JetBrains Mono', ui-monospace, 'Cascadia Code', Consolas, monospace` | 작업 ID, 도구 행동, 모델 ID, 마크다운 코드 블록, 배율·카운터 |
| **픽셀 포인트** | `--font-pixel` | `'Silkscreen', 'DungGeunMo', var(--font-mono)` | 상단 브랜드 타이틀, 픽셀 배지·HUD 태그(짧은 영문/숫자 중심) |

### 3.2. 타입 스케일과 간격

- **기본 크기**: `14px` (`0.875rem`, 줄간격 `1.55`) — 데스크톱 정보 밀도와 가독성 균형. 모바일 입력 필드(`input`, `select`, `textarea`)는 iOS 자동 확대 방지를 위해 `16px` (`1rem`) 유지.
- **제목 단계**: 브랜드 타이틀은 `--text-md`(`1rem`), 모바일에서 `--text-sm`(`0.8125rem`)을 사용합니다. 상위 화면 제목은 `--text-lg`(`1.125rem`), 공통 패널 제목은 `--text-md`(`1rem`), 보조 텍스트는 `--text-xs`~`--text-sm`을 사용합니다. [헤더 CSS](../../frontend/src/app/AppHeader.css) · [화면 제목 CSS](../../frontend/src/app/SectionView.css) · [패널 CSS](../../frontend/src/shared/ui/Panel.css)
- **간격 단위**: 16px 기준으로 `--space-1`부터 `--space-6`까지 `4/8/12/16/20/24px`, `--space-8`은 `32px`입니다.

### 3.3. 픽셀 보더·섀도우·상호작용 규칙

- **각진 픽셀 프레임**: `--radius-pixel`(`2px`), `--radius-sm`(`4px`), `--radius-md`(`6px`)와 `--border-width-pixel`(`2px`)을 사용합니다. 하드 그림자는 `--shadow-pixel-sm`(`0 2px 0 0 #090e14`), `--shadow-pixel-md`(`0 4px 0 0 #090e14`)와 `--bevel-inset`의 상단 1px 하이라이트를 조합합니다.
- **버튼 누름 피드백**: `:active` 시 `translateY(1px)`와 하단 그림자 축소로 아케이드 버튼 감각을 제공합니다.
- **포커스 링**: `:focus-visible`에 `outline: 2px solid var(--accent-primary); outline-offset: 2px;`를 일관 적용합니다.
- **모션 절제**: `prefers-reduced-motion: reduce`일 때 [기본 CSS](../../frontend/src/styles/base.css)는 CSS 애니메이션·전환 시간을 `0.01ms`로 줄이고 애니메이션을 한 번만 반복합니다. 캔버스 모션은 좌석 제어기에서 따로 처리합니다.

## 4. 공통 UI 컴포넌트 규격

| 컴포넌트 | 변형(Variant) 및 규칙 |
| --- | --- |
| **Button** | `primary`(Deep Slate Blue 배경), `secondary`(패널보다 밝은 표면), `ghost`(보조), `success`(승인·확정), `danger`(거절·삭제). `48rem` 미만에서 `md`·`sm` 모두 최소 높이 `44px`. |
| **Badge** | `--radius-pixel`(`2px`), 선택적 왼쪽 `6px` 도트, 상태별 틴트 배경과 `1px` 테두리. |
| **Panel / Card** | `--bg-surface` 배경, `2px solid --border-default`, 헤더 영역과 본문 영역을 `--border-subtle`로 구분. |
| **Tabs** | `underline`(상단 내비게이션), `segmented`(작업 지시 유형 및 결과 보기 모드), `pills`(작업 목록 상태 필터). 권한 모드 A·B·C는 별도 라디오 그룹인 `PermissionModeSelector`를 사용합니다. |
| **AlertBanner** | `info` / `warning` / `danger` / `success`, 좌측 4px 강조 바, `role="status"` 또는 `role="alert"` 명시. |
| **ConfirmDialog** | `<dialog>` 기반으로 예약 삭제·API 키 삭제 등 확인 동작을 처리합니다. Escape로 닫기와 호출 요소로의 포커스 복원을 지원합니다. |

작업 상세의 Workspace Explorer는 공통 `Panel`, `Button`, `Tabs`, `Badge`, `AlertBanner`와 기존 표면·테두리 토큰을 사용합니다. 데스크톱은 파일 탐색과 미리보기를 두 열로 두고, `48rem` 이하에서는 한 열로 쌓습니다. 긴 코드 줄은 미리보기 안에서 가로 스크롤하며, diff는 `+`·`-` 접두사와 상태 색을 함께 표시합니다. 폴더와 파일은 네이티브 버튼으로 탐색하고 코드 스크롤 영역도 키보드 포커스를 받습니다.

`48rem` 미만의 공통 버튼·탭과 주요 입력은 터치 조작에 필요한 최소 높이를 적용합니다. `48rem`·`64rem`에서 바뀌는 화면 배치는 [UI/UX 화면 배치](UI_UX_ARCHITECTURE.md#3-화면-배치-와이어프레임)에서 확인할 수 있습니다.

## 5. 16px 픽셀 오피스 에셋 활용 및 보강 규격

### 5.1. 맵·그리드·레이어 기준

- **캔버스 크기**: `576 × 448` px (`36 × 28` 타일, 타일당 `16 × 16` px)입니다. 장면 텍스처의 PixiJS 스케일 모드는 `nearest`이며, 캔버스에는 CSS `image-rendering: pixelated`를 적용합니다. [오피스 구조](../../frontend/src/engine/world/createOfficeStructure.ts) · [캔버스 CSS](../../frontend/src/App.css)
- **15석 고정 맵 유지**: 중앙 아래 6석(`office-lower-row-1~3-left/right`), 중앙 위 5석(`office-upper-row-1~2-left/right`, `office-upper-top-center`), 프로젝트실 4석(`project-room-top/bottom-left/right`).
- **공간 구획 및 바닥 틴트**:
  - 공용 바닥 (`16..560, 28..436`, `floor_6.png`, `0xbc956f`). 방별 바닥을 얹은 뒤 중앙 업무 공간은 `160..416, 28..362`에 드러납니다.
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

- **좌석 상태 표시**: [좌석 시각 처리](../../frontend/src/engine/world/officeSeatVisuals.ts)는 실행 중인 좌석에 모니터 프레임 또는 후면 화면 빛과 실행 말풍선을 표시합니다. 대기·승인 대기에는 같은 말풍선 아이콘을 사용하며, 승인 대기에만 상하 움직임을 적용합니다. 실패 좌석은 실패 아이콘을 표시하고 유휴 좌석은 아이콘을 숨깁니다.
- **오피스 감소 모션**: 감소 모션에서는 자동 착석 애니메이션과 승인 대기 말풍선의 움직임을 멈춥니다. 사용자가 시작한 대표실 왕복 시연은 기존 경로와 속도로 실행됩니다.

- **배치와 충돌 정의**: [업무 좌석·회의 테이블 배치](../../frontend/src/engine/world/officeFurniturePlacements.ts)와 [러그·방 소품 배치](../../frontend/src/engine/world/officeDecorPlacements.ts)는 Pixi 객체 생성 전에 좌표·레이어·충돌 범위를 정의합니다. 문지방은 충돌을 등록하지 않으며, PM 좌석은 캐릭터가 현재 위치에서 이동을 시작할 수 있도록 책상 충돌 목록에서 제외합니다. [방 바닥·벽 생성](../../frontend/src/engine/world/createOfficeStructure.ts)과 [장면 조립](../../frontend/src/engine/world/createOfficeLayout.ts)은 기존 렌더링 및 충돌 여백 적용 순서를 유지합니다.

### 5.2. 외부 에셋과 오피스 내 배치

[에셋 디렉터리](../../frontend/public/assets/) 기준 원본 경로와 PNG 크기입니다. 실제 배치 크기와 위치는 [방 소품 배치](../../frontend/src/engine/world/officeDecorPlacements.ts)와 [업무 가구 배치](../../frontend/src/engine/world/officeFurniturePlacements.ts)에서 확인합니다. 출처와 이용 조건은 [에셋 라이선스](../../frontend/public/assets/LICENSE)에 기록되어 있습니다.

| 분류 | 원본 파일 경로와 크기 | 현재 장면에서의 활용 |
| --- | --- | --- |
| 바닥·벽 | `floors/floor_0.png`, `floors/floor_3.png`, `floors/floor_6.png`, `floors/floor_7.png` (각 `16 × 16`), `walls/wall_0.png` (`64 × 128`) | 방 바닥과 러그 표면, 벽 아틀라스에서 `16 × 32` 영역 사용 |
| 대표실 | `furniture/DESK/DESK_FRONT.png` (`48 × 32`), `furniture/SOFA/SOFA_FRONT.png` (`32 × 16`), `furniture/SOFA/SOFA_SIDE.png` (`16 × 32`), `furniture/COFFEE_TABLE/COFFEE_TABLE.png` (`32 × 32`), `furniture/DOUBLE_BOOKSHELF/DOUBLE_BOOKSHELF.png` (`32 × 32`), `furniture/LARGE_PAINTING/LARGE_PAINTING.png` (`32 × 32`) | 대표실 업무 책상·응접 코너·벽면 |
| 회의실·프로젝트실 | `furniture/WHITEBOARD/WHITEBOARD.png` (`32 × 32`), `furniture/CLOCK/CLOCK.png` (`16 × 32`), `furniture/LARGE_PLANT/LARGE_PLANT.png` (`32 × 48`), `furniture/SMALL_TABLE/SMALL_TABLE_SIDE.png` (`16 × 48`), `furniture/POT/POT.png` (`16 × 16`) | 화이트보드·시계는 두 구역에, 큰 화분·사이드 테이블·주전자는 회의실 소품에 사용 |
| 탕비실 | `furniture/COFFEE/COFFEE.png`, `furniture/WOODEN_BENCH/WOODEN_BENCH.png`, `furniture/CUSHIONED_BENCH/CUSHIONED_BENCH.png`, `furniture/BIN/BIN.png` (각 `16 × 16`) | 카페 테이블과 의자·카운터 주변 |
| 쇼룸과 전역 장식 | `furniture/BOOKSHELF/BOOKSHELF.png` (`32 × 16`), `furniture/SMALL_PAINTING/SMALL_PAINTING.png`, `furniture/SMALL_PAINTING_2/SMALL_PAINTING_2.png`, `furniture/PLANT/PLANT.png`, `furniture/PLANT_2/PLANT_2.png`, `furniture/CACTUS/CACTUS.png`, `furniture/HANGING_PLANT/HANGING_PLANT.png` (그림·화분 각 `16 × 32`) | 쇼룸, 중앙 벽면과 방 모서리 |
| 모니터 | `furniture/PC/PC_FRONT_OFF.png`, `furniture/PC/PC_FRONT_ON_1.png`~`PC_FRONT_ON_3.png`, `furniture/PC/PC_BACK.png` (각 `16 × 32`) | 업무 좌석 모니터의 앞면 프레임과 후면 모니터 |
| 펫 | `pets/claudio/pet.png`, `pets/gitcat/pet.png` (각 `96 × 96`) | 쇼룸의 Claudio와 탕비실의 GitCat. 시트의 `(48, 0)`에서 `16 × 32` 프레임을 사용하며 이동 충돌을 등록하지 않음 |

`carpets/carpet_0.png`~`carpet_2.png`(`64 × 64`), `furniture/TABLE_FRONT/TABLE_FRONT.png`(`48 × 64`), `furniture/SMALL_TABLE/SMALL_TABLE_FRONT.png`(`32 × 32`), `furniture/PC/PC_SIDE.png`(`16 × 32`)도 보유합니다. 현재 러그는 [바닥 타일과 픽셀 프레임](../../frontend/src/engine/world/officeDecorRooms.ts)을 조합해 그립니다.

### 5.3. 캐릭터 스프라이트 시트 및 애니메이션 규격

캐릭터 시트는 원본 `characters/char_0.png`~`char_5.png`와 팔레트 변형 `characters/char_6.png`~`char_11.png`로 총 12종입니다. 각 시트는 `112 × 96` px, **7열 × 3행, 프레임당 `16 × 32` px**입니다. [캐릭터 프레임 적용 코드](../../frontend/src/engine/world/createOfficeCharacter.ts)

| 적용 축 | 위치 | 동작 용도 |
| --- | --- | --- |
| 방향별 행 | `y=0` 아래, `y=32` 위, `y=64` 오른쪽 | 왼쪽은 오른쪽 행을 좌우 반전 |
| 걷기·정지 열 | `0`, `1`, `2` | 걷기 사이클 `[0, 1, 2, 1]`, `1`은 기본 정지 |
| 타이핑 열 | `3`, `4` | PM·Developer·Editor의 실행 중 모션 |
| 읽기 열 | `5`, `6` | Researcher·Planner·QA의 실행 중 모션 |

- **팔레트 변형 제작 기준**: 기존 시트와 같은 프레임 배치와 1px 어두운 외곽선(`#1a1c2c` 계열)을 유지하고 헤어·상의·하의 팔레트만 치환합니다. 기존 변형 시트의 출처는 [에셋 라이선스](../../frontend/public/assets/LICENSE)에 기록되어 있습니다.
- **발 기준 좌표(충돌 검사)**: `16 × 32` 스프라이트 좌상단 기준 `(x + 8, y + 30)`을 발 중앙점으로 사용하며, 새 변형 시트도 동일하게 맞춥니다.

### 5.4. 프로젝트 제작 소품의 파일·배치 규격

아래 파일은 [커스텀 에셋 디렉터리](../../frontend/public/assets/custom/)에 있습니다. 새 소품은 기존 픽셀 그리드와 원본 장식 스타일을 따릅니다.

| 소품 | 원본 PNG 크기 | 현행 배치와 제작 기준 |
| --- | --- | --- |
| 창문 `window_wide.png` | `48 × 16` | 상단 외벽의 대표실과 중앙 업무 공간에 `y=8`로 배치. 다크 스카이 유리와 1px 창틀 |
| 문지방 `door_threshold_v.png` / `door_threshold_h.png` | 각각 `12 × 40` / `76 × 12` | 방 수직 통로와 쇼룸·하단 수평 통로에 맞춰 렌더링 크기 조정. 통로의 이동 충돌 제외 |
| 탕비실 카운터 `pantry_counter.png` | `48 × 28` | 탕비실의 `(470, 232)`에 배치. 우드·스테인리스 톤을 맞춤 |
| 정수기 `water_cooler.png` | `16 × 32` | 탕비실과 중앙 업무 공간에 배치. 상단 하늘색 물통과 밝은 회색 본체 |
| 책상 소품 `desk_papers.png`, `desk_mug.png` | 각각 `16 × 16` | 책상 모서리에 배치. 업무 화면과 캐릭터 시인성을 유지 |
| 상태 아이콘 `status_running.png`, `status_approval.png`, `status_failed.png`, `status_done.png` | 각각 `16 × 16` | 캔버스와 범례는 실행·대기열/승인 대기·실패 아이콘을 사용. 완료 아이콘은 보유 에셋 |

### 5.5. 라이선스 및 향후 확장 기준

- [에셋 라이선스](../../frontend/public/assets/LICENSE)에 프로젝트 제작 `custom/` 소품, 팔레트 변형 시트, 외부 에셋의 출처와 이용 조건을 구분합니다. 가구·타일·펫과 캐릭터 배포 파일은 [Pixel Agents](https://github.com/pixel-agents-hq/pixel-agents)의 MIT 고지에 따릅니다. 캐릭터 원화 출처인 [MetroCity](https://jik-a-4.itch.io/metrocity-free-topdown-character-pack)의 CC0 1.0 기록과 변형 시트 표기도 함께 보존합니다.
- 추후 32×32 고밀도 에셋 팩으로 교체할 때를 대비해 캔버스 배치 로직은 **논리 좌석 ID(`seat_id`)와 에셋 메타(크기·앵커)를 분리**하는 구조를 유지합니다.
