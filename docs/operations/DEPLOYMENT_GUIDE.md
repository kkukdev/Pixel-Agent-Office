# 서버 배포

Docker Compose로 Pixel Agent Office를 설치하고 Cloudflare Tunnel을 통해 접속하는 방법입니다. 저장소에서 제공하는 Compose 구성은 `linux/amd64`를 대상으로 합니다. 아래 설치·빌드·기동 및 GitHub·Cloudflare 변경은 운영자가 직접 수행합니다.

## 설치 전 준비

- Docker Engine과 Compose 플러그인을 사용할 수 있는 Linux x86-64 서버
- Cloudflare에서 관리하는 도메인과 해당 도메인에 Tunnel 및 Access를 설정할 권한
- 리뷰할 저장소에 설치할 GitHub App과 오피스에 로그인할 관리자 GitHub 계정
- 작업에 사용할 LLM 공급자의 API 키

Nginx는 프런트엔드를 제공하고 `/api/`와 SSE를 FastAPI로 전달합니다. API와 통합 워커는 같은 백엔드 이미지를 사용하고, 서버에 저장된 SQLite와 설정 파일을 공유합니다. 같은 Docker 호스트에서 별도로 실행한 `cloudflared`가 오피스 Nginx에 연결합니다.

## 컨테이너 구성과 역할 (4개 서비스)

`compose.yaml`은 역할별로 분리된 **4개 서비스**(상시 실행 3개 + 일회성 초기화 1개)로 구성됩니다.

| 서비스 | 실행 형태 | 존재 의의 및 담당 역할 |
| --- | --- | --- |
| **`migrate`** | 일회성 (`Exited (0)`) | `data/`를 마운트해 `alembic upgrade head` 실행. 성공해야 `api`와 `worker` 기동 |
| **`api`** | 상시 실행 | FastAPI REST API, SSE 실시간 스트림, GitHub OAuth 세션, 웹훅 서명 검증 및 설정·시크릿 저장 |
| **`worker`** | 상시 실행 | `unified_worker` 단일 스레드 풀로 PR 리뷰, `config/agents.yaml` 전체 역할 명령, 정기 리서치 회차를 공정 라운드로빈 병렬 처리(`config/`·`secrets/` 읽기 전용 격리) |
| **`web`** | 상시 실행 | `api` 헬스체크 통과 후 기동. Docker 네트워크에서 React 정적 파일, `/api/`·SSE(8080), GitHub 웹훅 전용 리스너(8081) 제공 |

[Compose 구성](../../compose.yaml)은 `data/`를 `migrate`·`api`·`worker`에 바인드 마운트합니다. `api`와 `worker`는 `config/`와 `secrets/`도 사용하며, 워커의 설정·시크릿 마운트에는 읽기 전용 권한을 적용합니다. `web`만 외부 Tunnel 네트워크에 접속합니다. 호스트 포트 게시 없이 `cloudflared`가 Docker 네트워크의 `web`에 연결합니다. [Nginx 설정](../../infra/nginx/default.conf) · [Compose 시작 순서](https://docs.docker.com/compose/how-tos/startup-order/)

## 저장소와 운영 파일 준비

서버에서 애플리케이션을 관리할 계정으로 저장소를 클론합니다. 아래 경로는 예시입니다. 이후 명령은 `compose.yaml`이 있는 디렉터리에서 실행합니다.

```bash
git clone https://github.com/kkukdev/Pixel-Agent-Office.git pixel-agent-office
cd pixel-agent-office
```

데이터와 키를 저장할 디렉터리를 만들고 설정 파일을 준비합니다. `id -u`와 `id -g`를 실행해 관리 계정의 UID와 GID를 확인합니다.

```bash
mkdir -p data secrets
test -f .env || cp .env.example .env
test -f config/repos.yaml || cp config/repos.example.yaml config/repos.yaml
chmod 700 data secrets
chmod 600 .env
```

`.env`의 `OFFICE_UID`와 `OFFICE_GID`를 확인한 값으로 설정합니다. `migrate`, API, 워커는 이 UID·GID로 실행합니다. 운영 계정은 `data/`, `config/`, `secrets/`에 쓸 수 있어야 하며, 워커 컨테이너는 설정과 시크릿을 읽기 전용으로 사용합니다. Compose는 바인드 마운트의 호스트 디렉터리를 자동 생성하지 않습니다.

### GitHub App 설정

설치 환경에서 사용할 GitHub App을 등록하고 리뷰할 저장소에 설치합니다. PR을 읽고 리뷰를 생성하려면 `Contents`와 `Pull requests` 읽기 권한이 필요합니다. GitHub PR에 결과를 게시하려면 App에 `Pull requests` 쓰기 권한을 부여합니다. 자동 게시와 관리자 수동 게시의 저장소 공개 범위는 아래 조건을 따릅니다. [GitHub App 등록 문서](https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/registering-a-github-app)

코드에서 설치 토큰과 저장소 접근은 [GitHub 클라이언트](../../backend/app/infrastructure/github/github_client.py), PR 조회와 리뷰 게시는 같은 패키지의 [PR 조회 모듈](../../backend/app/infrastructure/github/github_pull_requests.py)과 [리뷰 게시 모듈](../../backend/app/infrastructure/github/github_review_publisher.py)이 담당합니다. 웹훅 수신은 [리뷰 모듈의 웹훅 라우터](../../backend/app/modules/reviews/github_webhook.py)가 `/api/webhooks/github`에서 처리합니다.

- 서버 `.env`에 `GITHUB_APP_ID`, `GITHUB_APP_CLIENT_ID`, `GITHUB_APP_CLIENT_SECRET`, `GITHUB_AUTH_ADMIN_USER_ID`를 입력합니다. 관리자 식별자는 해당 GitHub 계정의 숫자 ID입니다.
- GitHub App의 Redirect URI와 `.env`의 `GITHUB_AUTH_REDIRECT_URI`에 같은 운영 HTTPS 주소를 설정합니다. 예를 들어 운영 호스트가 `office.example.com`이면 주소는 `https://office.example.com/api/auth/github/callback`입니다.
- `config/repos.yaml`에 오피스에서 사용할 `project_id`, 리뷰할 저장소의 `repo_id`, 해당 GitHub App의 `installation_id`를 입력합니다. GitHub App 개인 키는 `secrets/github-app.pem`에 저장하고 `chmod 600 secrets/github-app.pem`을 적용합니다.

프로젝트 목록은 허용 목록과 로그인 사용자가 접근할 수 있는 App 설치·저장소의 조합을 대조합니다. PR 조회와 리뷰 접수는 해당 저장소로 제한된 설치 토큰의 범위를 확인합니다. 프로젝트 조회·리뷰 접수 라우터와 허용 목록 로더는 [프로젝트 모듈](../../backend/app/modules/projects/)에 있습니다.

#### GitHub 리뷰 게시 조건

- `review_publish_mode: internal`은 보고서를 오피스에 저장합니다. `github`와 `both`는 보고서 생성 후 GitHub에 자동 게시하며, 이 경우 비공개 저장소와 게시가 허용되는 권한 모드(B 또는 C)가 필요합니다. `both`는 GitHub 게시에 실패해도 오피스에 보고서를 남깁니다.
- 관리자가 작업 상세에서 수동으로 게시할 때는 아직 게시되지 않은 완료 보고서와 현재 허용 목록에 일치하는 App 설치가 필요합니다. 공개 저장소도 수동 게시할 수 있습니다. 자동·수동 게시 모두 App의 `Pull requests` 쓰기 권한을 사용하며, 새 리뷰를 보낼 때 PR이 열려 있고 base·head 커밋이 보고서 작성 시점과 같은지 확인합니다. [게시 서비스](../../backend/app/modules/reviews/publication_service.py) · [GitHub 리뷰 게시 모듈](../../backend/app/infrastructure/github/github_review_publisher.py)

### 작업 실행 설정

LLM API 키와 웹 검색 API 키(Tavily·Brave, 선택 사항)는 첫 로그인 후 관리자 설정 화면에서 등록할 수 있습니다. 파일로 미리 준비하려면 [`secrets/providers.env.example`](../../secrets/providers.env.example)을 참고해 `secrets/providers.env`를 만들고 `chmod 600 secrets/providers.env`을 적용합니다. 역할별 모델 설정이 없으면 기본 공급자는 NVIDIA입니다.

LLM과 웹 검색은 [공용 공급자 키 저장소](../../backend/app/infrastructure/llm/provider_secrets.py)를 사용합니다. 키 파일에 항목이 정의돼 있으면 파일 값을 사용하고, 정의되지 않았을 때만 환경 변수를 확인합니다.

웹 검색은 설정된 공급자 순서에 따라 실패 시 다음 공급자를 시도합니다. 본문 추출을 켜면 Tavily를 사용하며, 본문을 가져오지 못한 URL은 검색 결과의 스니펫을 사용합니다. 공급자 호출과 결과 가공의 코드 위치는 [백엔드 이전 계획](../development/REFACTORING_PLAN.md#3-백엔드-목표-구조)에서 확인할 수 있습니다.

명령과 PR 리뷰는 역할별 기본 검색 모드와 회전·쿼리·시간 예산을 [공용 검색 파이프라인](../../backend/app/modules/research/web_search_pipeline.py)에서 적용합니다.

역할·스케줄러·공급자·웹 검색 설정을 파일에서 관리하려면 `config/`의 예제 파일을 참고합니다. 통합 워커(`worker`)는 `config/agents.yaml`에 정의된 전체 역할을 동적으로 읽어 처리하므로 역할을 조정해도 `compose.yaml` 명령을 수정할 필요가 없습니다. [Compose](../../compose.yaml)의 `python -m app.tasks.unified_worker --watch`는 기존 모듈 경로를 통해 [통합 워커](../../backend/app/workers/unified_worker.py)의 `main()`을 호출합니다.

역할별 주·예비 모델은 `config/providers.yaml`, 검색 공급자 순서와 역할별 검색 정책은 `config/search.yaml`에 저장합니다. 모델 설정 화면에서 조정하는 역할별 실행 한도는 `config/agents.yaml`, 전역·모델별 한도는 `config/scheduler.yaml`에 저장합니다. [공급자 설정 모듈](../../backend/app/modules/providers/) · [검색 설정 모듈](../../backend/app/modules/research/)

선택적 `config/runtime-profiles.yaml`에 실행 프로필과 프로젝트별 허용·자동 선택 규칙을 선언할 수 있습니다. 기본 `existing-api` 프로필은 기존 `config/providers.yaml`을 사용합니다. 모델 설정의 `런타임` 탭에서 CLI 실행 준비 상태를 확인합니다. 직접 명령에서 선택한 프로필을 저장하려면 기존 배포 절차의 DB 마이그레이션으로 리비전 `0022` 이상을 적용해야 합니다. 유료 구독 CLI는 승인된 내부 실행기를 별도로 연결해야 실행 준비가 완료됩니다. [런타임 프로필 예제](../../config/runtime-profiles.example.yaml) · [단건 검증 절차](../../agent-server/README.md#런타임-선택과-구독-준비-상태-검증)

모델 설정 화면에서 새 API 키를 등록하면 공급자 인증이 성공한 뒤 공용 키 파일을 갱신합니다. 키 등록·삭제와 모델 응답 확인의 운영 이벤트에는 공급자, 결과 또는 오류 코드가 기록됩니다. [공급자 설정 서비스](../../backend/app/modules/providers/service.py)

웹 검색 키는 Tavily 또는 Brave 테스트 검색으로 확인한 뒤 같은 키 파일에 저장합니다. 역할별 검색 모드는 `config/agents.yaml`에 정의된 역할을 기준으로 검증합니다. 본문 추출의 총 문자 예산은 URL 하나의 상한 이상이어야 하며, 총 검색 쿼리 상한은 최대 검색 회전 수 이상이어야 합니다. [검색 설정 서비스](../../backend/app/modules/research/service.py)

### 구독 실행기와 오피스 로그인

[운영 실행기 구성](../../compose.runners.yaml)을 추가하면 관리자 화면에서 공식 계정 로그인을 시작할 수 있습니다. API와 워커가 전용 내부 네트워크로 실행기를 확인합니다. 두 공식 CLI의 패키지와 전용 인증 홈은 실행기에만 마운트됩니다.

1. Linux x86-64 서버에서 [Codex CLI 0.180.0](../../agent-server/README.md#codex-cli-실계정-읽기-검증), [Antigravity CLI 1.6.4](../../agent-server/README.md#antigravity-cli-개인-구독-읽기-poc)를 각각 준비합니다. 각 실행기에 별도 UID/GID `1000:1000`, 권한 `0700`의 전용 홈과 실행 UID가 읽을 수 있는 내부 토큰 파일을 준비합니다. 토큰 값은 서로 다른 URL-safe 문자열(32~128자)을 사용합니다. 공급자별 송신을 허용하는 별도 Docker 네트워크를 준비합니다.
2. 루트 `.env`에 아래 설정을 추가합니다. 각 환경 변수의 토큰 값은 같은 공급자의 토큰 파일 내용과 일치해야 합니다. 패키지·홈·토큰 파일에는 서버의 실제 절대경로를 사용합니다.

   | 공급자 | 설정 |
   | --- | --- |
   | Codex | `AGENT_SERVER_CODEX_PACKAGE`, `AGENT_SERVER_CODEX_HOME`, `AGENT_SERVER_CODEX_TOKEN_FILE`, `AGENT_SERVER_CODEX_NETWORK`, `AGENT_SERVER_RUNNER_CODEX_COMPOSE_TOKEN` |
   | Antigravity | `AGENT_SERVER_AGY_PACKAGE`, `AGENT_SERVER_AGY_HOME`, `AGENT_SERVER_AGY_TOKEN_FILE`, `AGENT_SERVER_AGY_NETWORK`, `AGENT_SERVER_RUNNER_ANTIGRAVITY_COMPOSE_TOKEN` |

3. 기존 `config/runtime-profiles.yaml`의 `runners:` 아래에 두 실행기를 추가합니다. 파일을 처음 만들면 [프로필 예제](../../config/runtime-profiles.example.yaml)의 `profiles:`도 함께 참고하세요. 같은 공급자의 로컬 ID와 이미 등록된 항목은 화면에서 운영용 ID로 변경할 수 있습니다.

   ```yaml
   runners:
     codex-compose: { runtime: codex_cli, host: pao-codex-internal, port: 8081 }
     antigravity-compose: { runtime: antigravity_cli, host: pao-antigravity-internal, port: 8080 }
   ```

4. 기존 독립 Codex 실행기를 쓰던 서버에서는 해당 실행기를 먼저 중지해 콜백 포트 1455·1457을 비웁니다. 저장소 루트에서 구성 확인 및 기동을 수행합니다. 운영 실행기 사용 중 업데이트할 때도 같은 두 파일을 지정합니다.

   ```bash
   docker compose -f compose.yaml -f compose.runners.yaml config --quiet
   docker compose -f compose.yaml -f compose.runners.yaml up -d --build
   docker compose -f compose.yaml -f compose.runners.yaml ps
   ```

5. 브라우저에서 **모델 설정 → 런타임 → 구독 실행기**로 이동한 뒤 `codex-compose`와 `antigravity-compose`를 각각 등록합니다.
   - **Codex** — 브라우저가 서버와 다른 PC에서 실행 중이면 그 PC에서 아래 SSH 터널을 먼저 열고 **ChatGPT로 로그인**을 누릅니다. 공식 동의 탭에서 로그인하면 Codex App Server가 루프백 콜백을 처리합니다. 콜백 게시 주소는 운영 서버의 `127.0.0.1`입니다. Docker Engine 28 미만에서는 같은 L2 네트워크에서 루프백 게시 포트에 접근할 수 있으므로 호스트 방화벽에서 외부 접근 차단을 확인하세요. [Docker 포트 게시와 루프백](https://docs.docker.com/engine/network/port-publishing/)

     ```bash
     ssh -N -L 127.0.0.1:1455:127.0.0.1:1455 -L 127.0.0.1:1457:127.0.0.1:1457 user@linux-host
     ```

   - **Antigravity** — **Google로 로그인**을 누르고, 준비되면 **Google 공식 동의 페이지 열기**를 선택합니다. Google이 표시하는 일회용 승인 코드를 오피스에 입력하면 같은 공식 CLI 세션으로 전달됩니다. 요청은 5분 후 만료됩니다. 계정을 변경할 때는 아래 명령으로 전용 홈에서 로그아웃한 뒤 오피스에서 **Google 연결 확인**을 누릅니다. 공식 링크가 나타나지 않을 때는 같은 절차에서 `logout`을 `login --no-browser`로 바꿔 터미널에서 확인할 수 있습니다. [Google 공식 CLI 명령](https://antigravity.google/docs/cli/reference/)

     ```bash
     docker compose -f compose.yaml -f compose.runners.yaml stop antigravity-read
     docker compose -f compose.yaml -f compose.runners.yaml run --rm --entrypoint /opt/agy/agy antigravity-read logout
     docker compose -f compose.yaml -f compose.runners.yaml up -d antigravity-read
     ```

계정 연결과 구독 실행 준비는 별도로 표시됩니다. 이 운영 구성은 로그인 확인용이며 Codex의 추가 비용 검증 차단 및 Antigravity의 별도 유료 플랜·크레딧 확인 절차가 적용됩니다. [구독 준비 상태 검증](../../agent-server/README.md#런타임-선택과-구독-준비-상태-검증)

### 프로젝트 Workspace checkout

기본값은 `workspace_checkout: false`입니다. 검증용 저장소만 [허용 목록](../../config/repos.example.yaml)에서 활성화하고, 대상 프로젝트의 [런타임 프로필](../../config/runtime-profiles.example.yaml)에 `workspace.workspace_id`와 고정할 40자리 커밋의 `workspace.snapshot_sha`를 선언합니다. 관리자 계정이 저장소에 접근할 수 있고 GitHub App 설치에 **Contents 읽기** 권한이 있어야 합니다. 과거 PR 리뷰 권한으로 checkout을 승인하지 않습니다. [GitHub 아카이브 권한](https://docs.github.com/en/rest/repos/contents#download-a-repository-archive-zip)

읽기 런타임을 지정한 직접 명령 또는 자동 PM 계획을 접수한 뒤, 같은 관리자 세션으로 `POST /api/projects/<project_id>/workspaces/<task_id>`에 `X-Office-Action: workspace-checkout`을 보내면 승인된 커밋의 작업별 스냅샷이 생성됩니다. 요청 본문 없이 호출하며 브랜치나 다운로드 URL은 입력하지 않습니다. 같은 경로의 `GET`으로 기준 SHA와 봉인본 SHA-256을 확인합니다. 최대 16 MiB 원본 다운로드, 4,000개 ZIP 항목, 파일별 8 MiB 및 48 MiB 추출 합계를 적용합니다.

봉인본은 백엔드의 `data/workspaces/`에 유지합니다. 사용을 마친 임시 읽기 경로는 제거되며, 프로세스가 강제 종료된 뒤 남은 임시 경로의 자동 회수는 P6 범위입니다.

Docker 없이 로컬에서 두 합성 프로젝트를 검증하려면 설치된 백엔드 환경의 `backend/`에서 다음을 실행합니다.

```sh
uv run --no-sync python -B -m unittest discover -s tests -p test_workspace_checkout.py -v
```

### Workspace 스냅샷 읽기 API

관리자 GitHub 세션과 현재 프로젝트의 저장소 접근권이 필요합니다. 저장소의 `workspace_checkout`을 활성화하고 [프로젝트 Workspace checkout](#프로젝트-workspace-checkout)으로 작업별 봉인본을 먼저 생성합니다. 모든 조회는 `GET`이며 성공 응답에 `Cache-Control: no-store`를 지정합니다.

기본 경로는 `/api/projects/{project_id}/workspaces/{task_id}`입니다.

| 경로 | 쿼리 | 반환 |
| --- | --- | --- |
| `/snapshots` | 없음 | 해당 작업의 봉인본 한 건을 목록으로 반환. `base_sha`는 커밋, `content_sha256`은 콘텐츠 조회 키 |
| `/tree` | `content_sha256`, 선택적 `path` | 해당 디렉터리의 즉시 하위 폴더·파일과 파일 크기. `path` 생략 시 루트 |
| `/file` | `content_sha256`, `path` | 원본 줄바꿈을 유지한 UTF-8 본문과 바이트 수. 최대 128 KiB |
| `/diff` | `content_sha256`, `base_task_id`, `base_content_sha256`, `path` | 비교할 두 스냅샷과 파일의 추가·삭제·수정·동일 여부 및 unified diff. 변경 비교는 파일당 1,000줄, 패치는 256 KiB로 제한 |
| `/events` | `Last-Event-ID` 헤더 선택 | 작업별 `workspace_snapshot_changed` SSE. 봉인 SHA-256이 이벤트 ID이며 본문은 프로젝트·작업·커밋·체크섬 메타데이터 |
| `/download` | `content_sha256`, `path` | 현재 승인된 UTF-8 파일의 원본 바이트를 첨부로 반환. 파일 보기와 같은 128 KiB 한도 |

두 비교 작업은 같은 프로젝트·설치·`workspace_id`여야 합니다. 이전에 봉인한 커밋을 비교하려면 해당 프로젝트의 `workspace_read_history`에 40자리 커밋 SHA를 명시합니다. 목록에서 SHA를 제거하면 해당 커밋의 Explorer 조회·비교 권한이 회수됩니다. 설정 예시는 [런타임 프로필 예제](../../config/runtime-profiles.example.yaml)를 참고합니다.

`path`는 `/`로 구분한 저장소 상대 경로입니다. 비밀 경로는 트리에서 제외하며 접근할 수 없는 경로는 `404`, 승인·체크섬 충돌은 `409`, 크기 한도 초과는 `413`, 바이너리나 UTF-8이 아닌 파일은 `415`로 응답합니다. 이 경로는 봉인 ZIP을 풀거나 GitHub에서 파일을 다시 내려받지 않습니다. 파일 이름 기반 제외 정책이므로 열람 허용 저장소에는 승인된 자료만 넣습니다.

웹에서는 스냅샷을 고정해 등록한 명령 또는 PM 작업의 상세에서 **Workspace Explorer**를 펼칩니다. 비교하려면 기준 작업 상세에서 전체 ID를 복사해 **비교 작업 ID**에 입력합니다. 비교 대상이 승인되면 현재·기준 파일 목록을 전환할 수 있습니다. 삭제된 파일은 기준 목록에서 선택한 뒤 **변경 사항**에서 확인합니다.

봉인 대기 중 게시 알림이 오면 Explorer가 스냅샷을 조회합니다. 탐색 중에는 폴더·파일과 기준 스냅샷 선택을 유지합니다. 변경을 감지하면 새 스냅샷을 여는 동작을 표시합니다. 연결은 최대 30초마다 갱신되고 브라우저가 마지막 이벤트 ID로 재연결합니다. 기존 `/api/events` 작업 상태 스트림은 별도로 동작합니다. 파일 탭의 **파일 다운로드**는 현재 보고 있는 파일의 체크섬과 접근권을 서버에서 다시 확인합니다.

### 격리 정적 Preview 빌드

`vite-static-v1`은 루트의 `index.html`에서 상대 경로로 연결한 정적 HTML·CSS·JS와 에셋을 처리합니다. 저장소의 Vite·PostCSS 설정, `public/` 자동 복사, 환경 파일 및 설치 스크립트는 실행에 사용하지 않습니다. 별도 패키지가 필요한 웹 앱은 이 프로필의 지원 범위를 확인해야 합니다.

1. Docker와 cgroup v2를 사용하는 Linux 운영 호스트에서 사용자가 저장소 루트의 [빌더 Dockerfile](../../preview-manager/Dockerfile)로 이미지를 준비합니다. 이미지 준비 단계에서만 Node 24·pnpm 12와 오피스 lockfile의 Vite를 사용합니다.

   ```sh
   docker build -f preview-manager/Dockerfile -t pixel-agent-office-preview:local .
   docker image inspect --format '{{.Id}}' pixel-agent-office-preview:local
   ```

2. 결과 `sha256:…` 이미지 ID를 대상 저장소의 `preview_builder_image_id`에 지정합니다. `workspace_checkout`을 활성화하고 현재 승인 커밋의 작업별 봉인본을 생성합니다. [저장소 설정 예제](../../config/repos.example.yaml)
3. 관리자 세션으로 `POST /api/projects/{project_id}/workspaces/{task_id}/preview/approval`에 `X-Office-Action: preview-build-approve` 헤더를 넣고 `{"profile":"vite-static-v1","content_sha256":"<봉인 SHA-256>"}`을 제출합니다. 반환된 JSON을 신뢰된 호스트에 저장하고 5분 이내에 기존 Python 3.13 환경에서 실행합니다. 빌더의 UID 1000 또는 호스트에서 매핑된 UID가 승인 파일과 해당 `sealed` 디렉터리를 읽을 수 있어야 합니다.

   ```sh
   python3 preview-manager/launch_preview.py --approval /path/approval.json --sealed /path/to/task/sealed
   ```

런처는 지정 이미지 ID를 로컬에서만 실행합니다. 빌더는 비루트 UID, capability 제거, 권한 상승 차단, 네트워크 없음, 읽기 전용 루트·입력, CPU 1개, 메모리 512 MiB·추가 스왑 0, PID 32개, 작업 tmpfs 96 MiB, 공유 메모리 8 MiB, Vite 90초를 적용합니다. 운영 DB·인증 홈·Docker 소켓은 마운트하지 않습니다. 산출물은 최대 512개·16 MiB이며 완료 응답은 체크섬·개수·용량을 제공합니다. 임시 산출물은 종료 시 회수됩니다. [Docker 자원 제한](https://docs.docker.com/engine/containers/resource_constraints/)

Docker 없는 테스트는 `backend/`에서 `PREVIEW_TEST_NODE`에 설치된 Node 실행 파일의 절대 경로를 지정한 뒤 실행합니다. 이 검증은 합성 저장소만 설치된 Vite에 전달합니다.

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p test_preview_build.py -v
```

### Preview 수명주기 운영

Preview 수명주기를 사용하려면 운영 API에 Alembic 리비전 `0025`를 적용하고 `serve_static.py`가 포함된 빌더 이미지 ID를 저장소 설정에 지정합니다. API와 신뢰된 Linux 호스트 컨트롤러의 환경에 동일한 전용 `PREVIEW_MANAGER_TOKEN`을 설정합니다. 토큰에 허용되는 문자는 영문자, 숫자, 밑줄, 하이픈이며 길이는 32~128자입니다. Compose에서는 API가 읽는 운영 `.env` 파일에 설정합니다.

컨트롤러는 같은 Linux 호스트에서 로컬 Docker 데몬과 오피스의 `data/workspaces` 디렉터리를 사용합니다. API에는 호스트에서 접근 가능한 루프백 HTTP 또는 전용 HTTPS로 연결합니다. 기본 Compose는 API 포트를 호스트에 노출하지 않으므로 루프백 연결이 필요하면 운영 Compose 오버라이드에서 API의 `ports`에 `127.0.0.1:8000:8000`을 추가합니다. 웹 진입점에서는 호스트 제어 채널을 차단합니다. 저장소 루트에서 컨트롤러를 실행합니다.

```sh
python3 preview-manager/controller.py --api-origin http://127.0.0.1:8000 \
  --workspaces /path/to/data/workspaces --lock /path/to/preview-manager.lock
```

한 API 배포에 한 호스트 컨트롤러를 연결하고 재시작 시 같은 Docker 데몬과 잠금 경로를 사용합니다. 실행이 이미 시작된 경우 컨트롤러가 실행 ID와 이미지 ID를 확인한 뒤 상태 확인을 이어갑니다. Preview 서버는 컨테이너 내부의 루프백에만 바인딩하고 포트를 게시하지 않습니다. [Docker none 네트워크](https://docs.docker.com/engine/network/drivers/none/)

관리 API 경로는 `/api/projects/{project_id}/workspaces/{task_id}/preview/runs` 기준입니다.

| 요청 | 입력 | 동작 |
| --- | --- | --- |
| `POST` | `X-Office-Action: preview-start`, JSON의 `profile`과 `content_sha256` | 현재 승인된 봉인본과 이미지로 실행 등록. 동일한 실행이 활성 상태면 기존 ID 반환 |
| `POST ?previous_run_id=…` | 동일 입력, `X-Office-Action: preview-rebuild` | 같은 봉인본과 이미지로 새 실행 예약. 이전 실행 정리 뒤 시작 |
| `GET` | 선택 `run_id` 쿼리 | 지정 실행 또는 최신 실행 조회 |
| `POST /{run_id}/stop` | `X-Office-Action: preview-stop` | 예약 취소 또는 실제 컨테이너 정리 요청 |

`building`에서 산출물 체크섬이 기록되면 `checking`으로 전환하고 내부 `HEAD /` 성공 후 `ready`가 됩니다. 빌드 실패와 HTTP 실패는 각각 `build_failed`와 `health_failed`로 남습니다. 실행은 등록 후 최대 15분이며, 예약은 5분 안에 시작해야 합니다. 전역 실행 슬롯 하나를 사용하며 컨테이너 정리를 확인하기까지 `stopping`으로 유지합니다. 상태와 체크섬은 SQLite에 남고 산출물은 실행 컨테이너의 임시 저장소에서 회수됩니다.

### 인증된 Preview 진입

**Workspace Explorer → Live Preview**에서 현재 봉인본을 실행하고, 상태를 확인한 뒤 **새 탭에서 열기**를 선택합니다. 같은 스냅샷으로 재빌드하면 새 실행 ID와 새 주소가 할당됩니다. 만료하거나 중지를 요청하면 이전 주소의 후속 요청이 거절됩니다. 오피스 GitHub 쿠키의 적용 범위는 오피스 호스트이고, Preview 페이지와 에셋은 별도 Access 애플리케이션으로 인증합니다.

아래 설정은 테스트용 도메인과 Linux 호스트에서 운영자가 직접 적용합니다.

1. 오피스와 다른 등록 가능 도메인에 Preview 실행용 와일드카드 DNS와 TLS를 준비합니다. 예를 들어 오피스가 `office.example.org`이면 Preview 기본 도메인을 `preview-example.net`으로 정하고 `*.preview-example.net`을 사용합니다. 실행 주소는 `https://<run-id>.preview-example.net/`입니다. [Cloudflare Access 와일드카드 범위](https://developers.cloudflare.com/cloudflare-one/access-controls/policies/app-paths/#wildcards)
2. 같은 Cloudflare 팀에 와일드카드 호스트 전체를 보호하는 별도 Access Self-hosted 애플리케이션을 만들고 오피스와 같은 관리자 이메일에만 **Allow**를 적용합니다. 해당 Tunnel 라우트에서 **Protect with Access**를 켜고 Preview 애플리케이션의 AUD를 사용합니다. 모든 Preview 요청에 원래 호스트와 `Cf-Access-Jwt-Assertion` 헤더가 전달되어야 합니다. [Cloudflare JWT 검증](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/authorization-cookie/validating-json/) · [Tunnel Access 옵션](https://developers.cloudflare.com/tunnel/reference/origin-parameters/#access-settings)
3. 운영 API 환경에 `PREVIEW_BASE_DOMAIN=preview-example.net`, `PREVIEW_ACCESS_AUDIENCE=<Preview 앱 AUD>`를 설정합니다. API는 `CF_ACCESS_TEAM_DOMAIN`, `CF_ACCESS_ADMIN_EMAIL`을 재사용하고 오피스의 `CF_ACCESS_AUDIENCE`와 같은 값은 거절합니다. `GITHUB_AUTH_REDIRECT_URI`에는 실제 오피스 호스트를 사용합니다. 기존 빌더 이미지에 [고정 정적 중계 코드](../../preview-manager/serve_static.py)가 포함되도록 갱신하고 새 이미지 ID를 저장소 설정에 반영합니다.
4. 기존 컨트롤러와 같은 Linux Docker 호스트에서 동일한 `PREVIEW_MANAGER_TOKEN`을 사용해 [게이트웨이](../../preview-manager/gateway.py)를 실행합니다. `--bind`에는 Tunnel 커넥터만 접근할 수 있도록 제한한 호스트 인터페이스 주소를 지정합니다. Tunnel 커넥터가 호스트에서 실행 중이면 `127.0.0.1`을 사용할 수 있습니다.

   ```sh
   python3 preview-manager/gateway.py --api-origin http://127.0.0.1:8000 --bind 127.0.0.1 --port 8079
   ```

5. Preview Tunnel의 원본을 커넥터에서 도달 가능한 게이트웨이 주소로 지정합니다. 위 루프백 예제에서는 `http://127.0.0.1:8079`입니다. 커넥터가 컨테이너에서 실행되면 그 컨테이너에서 접근 가능한 전용 호스트 인터페이스를 사용합니다. 오피스 Nginx 라우트는 기존 설정대로 운영합니다. Preview 응답에 Cloudflare 캐시 우회 규칙을 사용합니다.

게이트웨이는 HTML과 에셋마다 API에서 서명·AUD·관리자 및 현재 실행 승인을 확인합니다. 정적 파일은 컨테이너의 루프백에서 읽으며 요청 쿠키와 인증 헤더는 빌더에 전달하지 않습니다. 실제 운영 전에 로그아웃한 브라우저의 HTML·에셋 접근 거절, 승인된 새 탭 로드, 요청의 쿠키 범위, 중지 후 재조회 거절, 오피스 기존 경로를 확인합니다.

### Workspace 산출물과 보관

Alembic `0026`부터 산출물의 메타데이터는 SQLite에, 바이트는 기본 DB와 같은 볼륨의 `data/artifacts/`에 저장됩니다. API와 워커가 동일한 디렉터리에 접근하며 운영 계정만 읽고 쓸 수 있도록 디렉터리 `0700`과 파일 `0600`을 사용합니다.

경로는 `/api/projects/{project_id}/workspaces/{task_id}/artifacts` 기준입니다. 모든 요청은 접근 권한이 있는 GitHub 관리자 세션을 사용합니다.

| 요청 | 입력 및 결과 |
| --- | --- |
| `POST /diff` | `X-Office-Action: artifact-export-diff`. JSON의 `content_sha256`, `base_task_id`, `base_content_sha256`, `path`로 승인된 파일 한 건의 unified diff를 보관 |
| `POST /preview-report` | `X-Office-Action: artifact-export-preview-report`. JSON의 `content_sha256`, `run_id`로 같은 스냅샷의 준비 또는 종료 상태 리포트를 보관 |
| `GET` | 현재 권한으로 유효한 작업 산출물 목록 반환 |
| `GET /{artifact_id}` | 단일 산출물의 원본 스냅샷, 크기, SHA-256, 만료 시각 반환 |
| `GET /{artifact_id}/download` | 권한과 파일 무결성을 확인한 뒤 첨부 파일로 반환 |

같은 원본과 상태에 대해 보관 요청을 다시 보내면 유효한 산출물 ID와 만료 시각을 재사용합니다. Preview 리포트에는 실행 상태·시각·체크섬이 포함됩니다. diff는 Workspace의 기존 파일 및 비교 크기 제한을 적용하며 비교 기준의 권한도 유지되어야 다운로드할 수 있습니다. 만료 또는 권한 회수는 `404`, 저장 파일 유실·변조는 `409`로 응답합니다. 다운로드는 `Content-Digest` 헤더와 메타데이터의 `sha256`으로 검증할 수 있습니다. [첨부 응답 동작](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Content-Disposition) · [Content-Digest](https://www.rfc-editor.org/rfc/rfc9530.html#section-2)

보관 기간은 발행 시점부터 7일입니다. 보관 한도는 파일당 1 MiB, 작업당 16건, 저장소 전체 1,024건 및 128 MiB입니다. 만료된 파일은 즉시 조회·다운로드 대상에서 제외되며 삭제를 확인하기 전까지 용량에 포함됩니다. 통합 워커는 시작 후 작업 점유를 확인할 때 5분마다 만료 파일과 중단된 발행의 정리를 시도합니다. 슬롯이 계속 차 있으면 정리는 다음 점유 확인까지 늦어질 수 있습니다. 워커가 정지해 있거나 별도 일정으로 실행할 경우 운영자가 같은 DB·파일 볼륨에서 아래 명령을 실행할 수 있습니다.

```sh
docker compose run --rm --no-deps worker python -m app.modules.artifacts.maintenance --purge-expired
```

같은 Python 환경과 DB를 직접 사용하는 운영에서는 `backend/`에서 `python -m app.modules.artifacts.maintenance --purge-expired`를 실행합니다. 백업 및 복원은 [수동 백업과 복원](BACKUP_AND_RECOVERY.md#백업-만들기)을 따릅니다.

### 읽기 전용 Preview 콘솔

**Workspace Explorer → Live Preview → Preview 콘솔**에서 같은 스냅샷의 실행 단계와 정적 빌드·내부 HTTP 검사 결과를 확인합니다. 빌더의 고정 종료 코드로 격리·입력·Vite·시간 초과·산출물 검증 실패를 구별합니다. 컨트롤러의 HTTP 확인 실패와 실행 식별자 불일치도 별도 진단으로 표시됩니다. 원시 stdout·stderr, 호스트 경로, 자격 증명 및 저장소의 임의 문자열은 콘솔 데이터에 포함하지 않습니다.

콘솔은 해당 실행의 `GET /api/projects/{project_id}/workspaces/{task_id}/preview/runs/{run_id}/console?content_sha256=<봉인 SHA-256>`을 구독합니다. 한 이벤트는 최대 16개의 상태 기록을 포함하며, 재연결은 `Last-Event-ID` 이후부터 재생합니다. 화면은 최대 64줄을 유지합니다. 관리자 세션과 프로젝트·봉인본 접근권은 연결과 재생 과정에서 다시 확인합니다. [SSE 이벤트 형식](https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events/Using_server-sent_events)

준비 또는 정리 완료 상태에서 **Preview 리포트 보관**, 파일 비교에서 **변경 사항 보관**을 선택합니다. 같은 스냅샷의 **산출물** 목록에서 파일 크기와 만료 시각을 확인하고 내려받을 수 있습니다.

콘솔을 배포할 때는 API DB에 Alembic `0027`을 적용하고 호스트 컨트롤러와 빌더 이미지를 갱신합니다. 이전 실행의 콘솔에는 마이그레이션 시 관측한 최종 상태부터 표시됩니다.

### 작업별 Runner 승인 검증

1. 전용 검증 저장소의 고정 커밋에 결과에 표시해도 되는 4 KiB 이하 UTF-8 `workspace.txt`를 준비합니다. 프로젝트에 `workspace_checkout: true`를 지정하고 허용 프로필에 `workspace-check` (`runtime: fixture`)를 추가합니다.
2. 별도 테스트 워커의 실행을 잠시 멈추고 `POST /api/tasks/commands`에서 `instruction`에 `poc:workspace-read`, `runtime`에 `{"mode":"manual","capability":"workspace_read","profile_id":"workspace-check"}`를 전달합니다. 작업 ID에 대해 [프로젝트 Workspace checkout](#프로젝트-workspace-checkout)을 실행합니다. 작업 상세 결과는 샘플 본문을 표시하므로 테스트 데이터만 사용합니다.
3. 격리 구성을 검증할 때는 [전용 Compose 정의](../../agent-server/compose.workspace.yaml)의 `AGENT_SERVER_SEALED_WORKSPACE`에 해당 작업의 `sealed` 절대 경로, `AGENT_SERVER_WORKSPACE_TOKEN_FILE`에 UID 1000에서 읽을 수 있는 전용 토큰 파일을 지정합니다. Worker의 `AGENT_SERVER_WORKSPACE_PORT`는 `8082`, `AGENT_SERVER_WORKSPACE_TOKEN`은 같은 검증 토큰을 사용합니다. 이 Compose 서비스는 `network_mode: none`이므로 호스트의 워커는 직접 접속할 수 없습니다. 아래 로컬 테스트는 임시 루프백에서 요청·응답을 확인합니다. 실제 컨테이너 연결과 Linux 격리 상태는 별도 검증이 필요합니다.
4. 작업 상세에서 A 모드의 읽기 요청을 승인하거나 거절합니다. 승인되기 전에는 별도 만료 시각 없이 대기하고, 승인된 권한은 결정 시점부터 1시간 동안 유효합니다. B·C 모드는 같은 읽기 범위로 승인 대기 없이 진행합니다. 이 프로필의 검증에서는 쓰기·빌드·원격 변경을 허용하지 않습니다.

Docker 없는 Windows 환경에서는 저장소 루트에서 기존 백엔드 가상환경으로 다음 두 검증을 실행합니다.

```powershell
Push-Location backend
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p test_workspace_runner_policy.py -v
Pop-Location
Push-Location agent-server
..\backend\.venv\Scripts\python.exe -B -m unittest discover -s tests -p test_workspace_server.py -v
Pop-Location
```

## Cloudflare Tunnel과 Access 연결

오피스와 같은 Docker 호스트에서 `cloudflared`를 실행합니다. 연결할 Tunnel이 없다면 먼저 Cloudflare에서 Tunnel을 생성하고 커넥터를 실행합니다. 같은 호스트에서 사용 중인 커넥터가 있으면 해당 커넥터에 오피스 경로를 추가할 수 있습니다. [Cloudflare Tunnel 시작 가이드](https://developers.cloudflare.com/tunnel/get-started/)

오피스 Compose의 외부 네트워크 이름은 `cloudflare-tunnel-net`입니다. 처음 만드는 경우 `docker network create cloudflare-tunnel-net`을 실행합니다. 기존 외부 네트워크를 사용하려면 오피스 Compose의 `networks.tunnel.name`과 커넥터 Compose의 외부 네트워크 `name`을 실제 네트워크 이름에 맞춥니다. [Docker Compose 외부 네트워크 문서](https://docs.docker.com/compose/how-tos/networking/#use-an-existing-external-network)

`cloudflared`를 관리하는 별도 Compose 파일에 아래와 같이 공용 네트워크를 연결합니다. 예시의 `cloudflared`는 커넥터 서비스 이름입니다.

```yaml
services:
  cloudflared:
    networks:
      default: {}
      tunnel: {}
networks:
  tunnel:
    external: true
    name: cloudflare-tunnel-net
```

1. Cloudflare Access에 운영 호스트 전체를 보호하는 애플리케이션을 추가하고, 관리자의 접근을 허용합니다.
2. Tunnel에 운영 호스트를 등록하고 원본을 `http://pixel-agent-office-web:8080`으로 지정합니다. 해당 라우트에서 **Protect with Access**를 켭니다. [Cloudflare Access 설정](https://developers.cloudflare.com/tunnel/reference/origin-parameters/#access-settings)
3. `.env`의 `CF_ACCESS_TEAM_DOMAIN`에 `팀이름.cloudflareaccess.com`, `CF_ACCESS_AUDIENCE`에 오피스 Access 애플리케이션의 AUD 값, `CF_ACCESS_ADMIN_EMAIL`에 허용할 관리자 이메일을 입력합니다. 백엔드의 운영용 GitHub 로그인은 이 Access 구성의 인증을 사용합니다. [환경 변수 예제](../../.env.example) · [Access 설정 로더](../../backend/app/modules/auth/access_settings.py)

## 빌드와 기동

```bash
docker compose config --quiet &&
  docker compose build &&
  docker compose up -d web &&
  docker compose ps -a &&
  docker compose exec -T web wget -qO- http://127.0.0.1:8080/api/health
```

`docker compose up -d web`은 `migrate` → `api` → `web` 순서로 필요한 서비스를 시작합니다. `migrate`는 성공하면 `Exited (0)`으로 표시되고, API 상태 확인 결과는 `{"status":"ok"}`입니다. 마이그레이션 실패 또는 API 헬스체크 실패가 있으면 `docker compose logs --no-color migrate api`로 원인을 확인합니다.

운영 호스트에서 Cloudflare Access 인증과 GitHub 로그인을 차례로 진행합니다. 관리자 화면에서 사용할 공급자의 키와 역할별 모델을 저장한 뒤, 아래 명령으로 워커를 시작합니다.

```bash
docker compose up -d worker
docker compose ps -a
```

## 배포 검증

아래 예시의 `office.example.com`을 운영 호스트로 바꿔 실행합니다. 쿠키 없이 오피스 화면, 상태 확인 API, GitHub 세션 API에 각각 요청합니다. 각 경로가 Cloudflare Access 로그인으로 리디렉션되거나 인증 단계에서 차단되는지 확인합니다. 리디렉션이 있으면 상태 코드 뒤에 이동할 주소가 표시됩니다.

```bash
office_url='https://office.example.com'
for path in / /api/health /api/auth/github/session; do
  curl -q -sS -o /dev/null -w "${path} %{http_code} %{redirect_url}\n" "${office_url}${path}"
done
```

Cloudflare Access 인증을 마친 뒤 GitHub 연결 전에는 브라우저에서 `/api/auth/github/session`을 열었을 때 `401`을 확인합니다. 등록한 관리자 계정으로 GitHub 로그인을 완료한 뒤에는 같은 경로가 `200`을 반환합니다.

GitHub 로그인·콜백·로그아웃·세션 라우터와 Cloudflare Access 검증 및 설정 모듈은 [`backend/app/modules/auth/`](../../backend/app/modules/auth/)에 있습니다.

시험용 저장소에서 수동 PR 리뷰를 한 건 요청합니다. 설정한 `review_publish_mode`에 따라 오피스 또는 GitHub PR의 결과를 확인하고, 외부 게시가 필요한 경우 [GitHub 리뷰 게시 조건](#github-리뷰-게시-조건)을 적용합니다.

## 운영 상태와 로그 확인

API와 워커는 [공통 운영 로그 모듈](../../backend/app/core/operational_log.py)에서 JSON 로그를 표준 출력으로 기록합니다.

운영 호스트에서 관리자 GitHub 로그인을 마친 뒤 `/api/operations/status`를 열어 작업 큐 상태를 확인합니다. `review`는 PR 리뷰 큐이고, `command:researcher`처럼 `command:`로 시작하는 큐는 역할별 명령을 처리합니다. 응답에는 상태별 작업 수, 유효·만료 임대 수, 전체 동시 실행 한도가 표시됩니다.

통합 워커 컨테이너(`worker`)의 기동 상태와 로그는 서버의 프로젝트 디렉터리에서 한 번에 확인합니다. 특정 작업을 조사할 때는 작업 상세의 UUID로 로그를 검색합니다.

```bash
docker compose ps -a
task_id='작업 상세에 표시된 UUID'
docker compose logs --no-color --since=30m worker | grep -F "$task_id"
```

특정 역할 로그만 좁혀 보고 싶을 때는 `command:researcher` 또는 `"worker": "review"` 패턴으로 필터링할 수 있습니다. `task_claimed`는 작업을 가져온 시점, `task_outcome`은 결과 또는 대기 상태를 저장한 시점, `task_requeued`는 만료 임대를 복구한 시점입니다. `external_request_*` 이벤트에서 공급자, 호출 종류, 소요 시간과 실패 유형을 확인합니다. 작업 로그의 `run_id`로 워커의 시작과 종료, 재시작 전후의 실행을 구분할 수 있습니다. 작업 프롬프트, PR 변경 내용, 응답 본문과 자격 증명은 워커 이벤트 필드에 포함하지 않습니다.

`task_requeued`는 [점유 트랜잭션](../../backend/app/workers/task_claim.py)이 커밋된 뒤 기록됩니다. 복구된 작업을 같은 폴링에서 다시 점유할 수 있으며, 이전 임대 토큰으로 도착한 결과는 DB의 현재 실행 상태를 바꾸지 못합니다.

### 런타임 한도와 감사 로그

`/api/operations/status`의 `subscriptions`에서 Codex와 Antigravity의 마지막 저장 상태·오류 코드와 한도 관측·갱신 시각을 확인합니다. `waiting_for_quota_reset`이 참이면 같은 공급자의 모든 구독 프로필에 기록된 갱신 시각을 적용합니다. 시각은 Unix 초입니다. 운영 상태 API는 DB의 기존 기록만 읽습니다. 현재 계정·플랜·추가 크레딧 차단 및 잔여량은 모델 설정의 런타임 탭에서 조회합니다.

갱신 시각은 다음 상태 조회의 기준입니다. 실행 전에는 갱신 이후의 새 잔여량과 유료 플랜·추가 크레딧 차단 상태를 확인합니다. 소진이나 준비 실패로 종료된 구독 작업은 자동으로 재제출되지 않습니다. 예약 리서치는 기존 재시도 정책을 쓰며 `research_retry`에서 대기 건수와 가장 빠른 재시도 시각을 볼 수 있습니다.

| 이벤트 | 기록 시점 |
| --- | --- |
| `runtime_quota_blocked` | 공유 한도로 준비 단계에서 차단되거나 실행 중 소진이 보고된 경우 |
| `runtime_readiness_blocked` | 구독 연결·인증·과금 차단 등 준비 검증에 실패한 경우 |
| `runtime_status_retry` | 응답이 끊겨 같은 시도의 상태를 다시 조회한 경우 |
| `research_retry_scheduled` | 정기 리서치 재시도 시각을 정한 경우 |

감사 이벤트는 기존 표준 출력 JSON으로 내보냅니다. 토큰·계정 식별자·작업 지시·응답 원문은 기록하지 않습니다. 애플리케이션에는 감사 로그 파일이나 별도 보관 기간이 없으며, 기본 Compose도 로그 드라이버나 회전 설정을 지정하지 않습니다. 실제 보관 범위는 운영 호스트의 로그 드라이버와 수집기 설정에서 확인합니다. 작업과 실행 이력은 기존 SQLite 보관·백업 범위를 따릅니다.

### 런타임 중단 및 임대 만료 복구

- **연결 중단** · 워커는 기존 실행의 마감 시각과 2초 조회 예산 안에서 같은 시도의 상태를 조회합니다. Runner에 남은 종료 결과는 작업 Lease와 실행 순번이 일치하는 경우에만 저장됩니다.
- **Runner 재시작** · 시도 상태는 프로세스 메모리에 보관됩니다. 이전 결과를 확인할 수 없으면 작업 상세에 연결 실패가 기록됩니다. 워커는 기존 요청을 다시 보내지 않습니다.
- **작업 Lease 만료** · 정상 워커 폴링에서 만료된 시도를 처리합니다. 구독 Runner가 같은 시도를 실행 중이라고 응답하면 취소를 요청합니다. 취소를 확인할 수 없으면 `runtime_cancel_unconfirmed` 로그를 확인합니다. 종료 결과는 런타임에 `timed_out`, 작업에 `failed`로 표시됩니다. 예약 리서치는 기존 복구·재시도 정책을 사용합니다.

Docker 없이 임시 SQLite와 루프백으로 검증하려면 Windows `backend/`에서 다음을 실행합니다. 실제 컨테이너 재시작과 공급자 프로세스 종료는 배포 환경에서 확인해야 합니다.

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p test_runtime_recovery.py -v
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p test_workspace_runner_policy.py -v
```

## 업데이트와 데이터 유지

1. 배포 중인 소스의 커밋과 이미지 ID를 기록합니다. 실행 중인 작업이 끝나면 기존 배포 디렉터리에서 [업데이트 전 백업](BACKUP_AND_RECOVERY.md#백업-만들기)을 만들고 시험 복원까지 확인합니다. 바로 업데이트한다면 백업 가이드의 재기동 단계를 보류합니다.
2. 운영자가 새 소스의 Compose 설정을 확인하고 이미지를 빌드합니다. 새 마이그레이션을 시작하기 전에 기존 API와 워커가 정지했는지 확인합니다.

```bash
docker compose config --quiet &&
  docker compose build --pull &&
  docker compose up -d --remove-orphans web &&
  docker compose ps -a
```

3. 마이그레이션 성공, API 헬스체크, 관리자 로그인과 기존 작업 내역을 확인한 뒤 `docker compose up -d worker`로 워커를 시작합니다. 기존 10개 컨테이너 구성에서 전환한다면 예전 Compose로 워커를 먼저 중지합니다. `--remove-orphans`는 같은 Compose 프로젝트에 남아 있는 이전 서비스 컨테이너를 정리합니다.

SQLite와 작업 기록은 `data/`, 역할·저장소·공급자 설정은 `config/`, API 키는 `secrets/providers.env`에 저장됩니다. API와 워커가 새 컨테이너로 교체돼도 호스트의 같은 디렉터리를 사용합니다. API가 키 파일을 교체하면 워커는 새 요청에서 최신 키를 읽습니다. GitHub 로그인 세션은 API 메모리에 보관하므로 API 재시작 후에는 GitHub에 다시 로그인합니다.

### 이전 버전으로 롤백

업데이트 후 문제가 있으면 워커를 중지하고 운영자가 기존 배포의 API와 웹을 멈춥니다. 마이그레이션 결과와 배포 시점의 커밋·이미지 기록을 대조합니다. 이전 코드가 현재 DB 스키마와 설정을 읽을 수 있음을 확인한 경우에만 현재 데이터를 사용해 이전 버전으로 기동합니다.

스키마 호환을 확인할 수 없거나 데이터까지 되돌려야 하면 [운영 복원 절차](BACKUP_AND_RECOVERY.md#운영-복원에-적용하기)에서 업데이트 전 백업의 DB·설정·커밋을 함께 복원합니다. DB가 되돌아가도 백업 이후 발생한 GitHub 게시와 외부 실행은 남아 있으므로 대기 작업을 다시 처리하기 전에 결과를 대조합니다.

## 첫 릴리스 이후 · GitHub 웹훅 연결

수신 라우터와 전달 이력 저장소는 [리뷰 모듈](../../backend/app/modules/reviews/)에 있습니다. GitHub에는 기존 `/api/webhooks/github` 주소를 등록합니다.

자동·수동 리뷰 게시와 기존 게시 복구는 [게시 서비스](../../backend/app/modules/reviews/publication_service.py)에서 처리합니다. 전송 결과가 불확실하면 기존 리뷰를 확인하고 확인 결과를 외부 실행 이력에 기록합니다.

자동 PR 리뷰를 운영에 연결할 때 공용 Tunnel에 별도 웹훅 호스트(예: `webhook.example.com`)를 등록하고 원본을 `http://pixel-agent-office-web:8081`로 지정합니다. 이 호스트는 `POST /api/webhooks/github`만 전달하며, FastAPI가 GitHub 요청의 서명을 검증합니다.

GitHub App에 `https://webhook.example.com/api/webhooks/github`를 등록하고 PR 이벤트를 구독합니다. 서버 `.env`의 `GITHUB_WEBHOOK_SECRET`을 GitHub 웹훅 시크릿과 맞춥니다. 운영자가 시험 저장소의 `auto_review.enabled`를 켜고 허용 이벤트·브랜치·작성자·라벨·초안 조건을 확인합니다. 권한 모드 C의 자동 리뷰에는 `auto_review.confirm_autonomous: true`도 필요합니다. 정책에 맞는 PR 이벤트에서 리뷰가 등록되고 같은 전달을 재전송해도 작업이 중복 생성되지 않는지 시험합니다. [저장소 설정 예제](../../config/repos.example.yaml) · [GitHub App 웹훅 가이드](https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/using-webhooks-with-github-apps)
