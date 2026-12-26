# 읽기 전용 Agent Server PoC

민감정보 없는 [샘플 작업 공간](fixtures/workspace.txt)을 읽는 내부 Runner입니다. [독립 Compose](compose.yaml)는 컨테이너를 non-root로 실행하고 rootfs와 샘플 디렉터리를 읽기 전용으로 연결합니다. 별도의 내부 토큰 파일만 전달하며 네트워크는 컨테이너의 루프백으로 제한합니다. Python 표준 라이브러리 서버는 격리된 테스트에서 사용합니다. [멀티 런타임 설계](../docs/architecture/MULTI_RUNTIME_ARCHITECTURE.md#6-docker-및-인증)

## 내부 요청

컨테이너 안에서 `POST http://127.0.0.1:8080/internal/runs`로 다음 JSON을 보냅니다. `Content-Type: application/json`과 `Authorization: Bearer <토큰>`이 필요합니다.

```json
{
  "runtime_profile": "fixture-read",
  "workspace_id": "poc-fixture",
  "permission_profile": "read-only"
}
```

성공 시 파일 내용이 `status: completed`와 `summary`로 반환됩니다. 누락된 토큰은 `401`, 지원하지 않는 프로필·작업 공간·권한은 `422`로 거절됩니다. 허용된 요청 필드는 위 세 가지입니다.

## 설치 없는 HTTP 테스트

`agent-server/`에서 기존 Python 3.13으로 실행합니다. 테스트는 루프백의 임시 포트를 사용합니다.

```bash
python -B -m unittest discover -s tests -v
```

## 컨테이너 격리 확인

Docker Compose가 준비된 환경에서 사용자가 직접 실행합니다. 저장소 루트에서 시작하는 Bash 명령입니다. 빌드에 Python 3.13 기반 이미지가 필요합니다.

```bash
cd agent-server
export AGENT_SERVER_POC_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
docker compose config --quiet
docker compose build
docker compose up -d --no-build --pull never
```

서비스가 시작된 뒤 같은 터미널에서 아래 명령으로 설정이 실제 컨테이너에 적용됐는지 확인합니다.

```bash
docker compose exec -T agent-server python -B - <<'PY'
import json
import os
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from server import RUN_PATH, RUN_REQUEST, TOKEN_FILE

assert os.getuid() != 0
assert os.statvfs("/").f_flag & os.ST_RDONLY
assert os.statvfs("/workspace").f_flag & os.ST_RDONLY
assert {path.name for path in Path("/sys/class/net").iterdir()} == {"lo"}
for forbidden in ("/app/data", "/app/secrets", "/home/agent/.codex", "/var/run/docker.sock"):
    assert not Path(forbidden).exists(), forbidden

url = f"http://127.0.0.1:8080{RUN_PATH}"
headers = {"Content-Type": "application/json"}
body = json.dumps(RUN_REQUEST).encode()
try:
    urlopen(Request(url, body, headers), timeout=5).close()
except HTTPError as error:
    assert error.code == 401
    error.close()
else:
    raise AssertionError("미인증 요청이 거절되어야 합니다.")

headers["Authorization"] = f"Bearer {TOKEN_FILE.read_text(encoding='ascii').strip()}"
with urlopen(Request(url, body, headers), timeout=5) as response:
    result = json.load(response)
    assert result["status"] == "completed"
    assert result["summary"] == Path("/workspace/workspace.txt").read_text(encoding="utf-8").strip()
print("Runner 격리·인증·샘플 읽기 확인")
PY
```

검증을 마치면 테스트 프로젝트를 종료하고 셸의 토큰을 삭제합니다.

```bash
docker compose down
unset AGENT_SERVER_POC_TOKEN
```

## Codex CLI 실계정 읽기 검증

P1-02의 [별도 Compose](compose.codex.yaml)는 공식 Codex CLI `0.180.0`을 비대화형으로 한 번 실행합니다. 먼저 위의 HTTP 테스트를 실행합니다. Linux에서 같은 명령을 실행하면 실제 모의 자식 프로세스의 취소·시간 초과 테스트도 실행됩니다. Codex 실계정 확인과 아래의 샘플 워커 검증은 개별적으로 진행할 수 있습니다.

Linux Docker 환경에서 사용자가 다음 항목을 준비합니다.

- [공식 릴리스](https://github.com/openai/codex/releases/tag/rust-v0.180.0)에서 컨테이너 아키텍처에 맞는 `codex-package-x86_64-unknown-linux-musl.tar.gz` 또는 `codex-package-aarch64-unknown-linux-musl.tar.gz`를 받아 배포 서명을 확인합니다. 패키지 트리 전체를 저장소 밖에 압축 해제하고 `bin/codex`가 있는 디렉터리를 사용합니다.
- 저장소 밖에 이 테스트 전용 인증 홈을 만들고, 컨테이너의 UID/GID `1000:1000`으로 읽고 쓸 수 있게 소유권과 디렉터리 권한 `0700`을 설정합니다. 공식 CLI가 이 홈의 자격 증명을 관리합니다.
- OpenAI 로그인과 Codex 공급자 통신만 허용하도록 별도 테스트 네트워크의 egress를 구성합니다. Compose의 `external`은 이 네트워크를 연결하는 설정이며, egress 제한은 네트워크 운영 환경에서 적용합니다.

준비한 디렉터리와 네트워크의 실제 이름을 지정하고 `agent-server/`에서 실행합니다. 기본 이미지가 아직 없거나 소스가 바뀌었을 때 `docker compose build`로 갱신합니다.

```bash
export AGENT_SERVER_CODEX_PACKAGE=/절대/경로/코덱스-패키지
export AGENT_SERVER_CODEX_HOME=/절대/경로/전용-인증-홈
export AGENT_SERVER_CODEX_NETWORK=승인된-테스트-네트워크
docker compose build
docker compose -f compose.codex.yaml config --quiet
docker compose -f compose.codex.yaml run --rm --entrypoint /opt/codex/bin/codex codex-read \
  -c 'forced_login_method="chatgpt"' -c 'cli_auth_credentials_store="file"' login --device-auth
```

본인의 ChatGPT 계정으로 직접 로그인한 뒤, 계정 화면에서 **유효한 유료 구독, 남은 구독량, 자동 충전 꺼짐, 사용 가능한 추가 크레딧 없음**을 확인합니다. 확인할 수 있으면 다음 명령을 실행합니다. 옵션은 계정 소유자의 수동 확인을 기록하는 입력이며 CLI 로그인 상태만으로 추가 크레딧 설정이 자동 검증되지는 않습니다. [계정 인증](https://learn.chatgpt.com/docs/auth) · [크레딧 정책](https://help.openai.com/en/articles/12642688-chatgpt-rate-card-for-plus-pro-and-business)

```bash
docker compose -f compose.codex.yaml run --rm --name pixel-office-codex-read codex-read \
  --confirm-subscription-only
```

어댑터는 읽기 전용 마운트·고정 버전·ChatGPT 로그인·샌드박스의 인증 홈 접근 차단을 확인한 뒤 샘플 한 파일을 읽도록 요청합니다. `poc-read` 프로필은 샘플과 실행에 필요한 경로를 읽기 전용으로 열고 도구 네트워크를 끕니다. 샌드박스 검사에 실패하면 모델 요청을 보류합니다. JSONL 원문 대신 허용된 이벤트와 고정 샘플 일치 여부를 출력합니다. [Codex 권한 프로필](https://learn.chatgpt.com/docs/permissions) · [비대화형 출력](https://learn.chatgpt.com/docs/non-interactive-mode)

- `completed`는 CLI 정상 종료와 샘플 본문 일치를 확인한 결과입니다.
- `subscription_limit`은 구독 한도 소진이 확인된 상태입니다. 자동 재호출이나 API 키 전환을 수행하지 않습니다.
- 실행 중 다른 터미널에서 `docker stop pixel-office-codex-read`로 취소할 수 있습니다. 시간 초과나 취소 시 어댑터가 같은 프로세스 그룹을 종료하고, 일회용 컨테이너 종료 시 남은 컨테이너 프로세스도 정리됩니다. 버전·로그인·샌드박스 확인을 포함한 실행 제한은 120초입니다. 실계정 확인 호출은 승인된 최대 3회 범위에서 진행합니다.

## 통합 워커 샘플 검증

`backend/`에서 기존 가상환경으로 아래 테스트를 실행합니다. 테스트가 임시 SQLite와 루프백 Agent Server를 기동하고, 통합 워커 CLI를 호출해 작업 상세와 SSE의 `queued → running → completed` 전이를 확인합니다. 인증 실패와 Lease 교체 후 응답도 검증합니다.

```bash
uv run --no-sync python -B -m unittest discover -s tests -p test_fixture_worker.py -v
```

수동 단건 실행은 Alembic `0021`이 적용된 임시 테스트 DB를 사용하는 백엔드와 샘플 Agent Server가 같은 루프백을 공유하는 테스트 환경에서 진행합니다. 일반 워커를 실행하기 전에 테스트 앱에서 프로젝트 없이 Developer 직접 명령 `poc:fixture-read`를 등록하고, 생성된 UUID를 `FIXTURE_TASK_ID`에 지정합니다. `AGENT_SERVER_POC_TOKEN`은 샘플 서버에 설정한 내부 테스트 토큰과 일치해야 합니다.

```bash
uv run --no-sync python -B -m app.tasks.unified_worker \
  --fixture-task-id "$FIXTURE_TASK_ID" --fixture-runner-port 8080
```

명시한 대기 작업 한 건만 점유합니다. 통합 워커는 Agent Server에 고정 `fixture-read` 요청을 보내고, 작업 UUID와 Lease는 워커에 보관합니다. 결과는 기존 작업 상세에서 확인할 수 있으며, 구독 계정·API 공급자 호출은 발생하지 않습니다. 독립 [PoC Compose](compose.yaml)는 네트워크를 끈 구성이므로 호스트 워커와 함께 검증할 때는 위의 임시 DB·루프백 통합 테스트를 사용합니다.

## 런타임 선택과 구독 준비 상태 검증

P2-02는 선택한 독립 직접 명령 한 건을 분배하는 내부 워커 모드를 추가합니다. 임시 테스트 DB에서 명령 UUID를 지정하고 같은 DB에 일반 감시 워커를 띄우기 전에 실행합니다. 프로젝트의 `allowed_profiles`와 `automatic` 기능 규칙은 [런타임 설정 예제](../config/runtime-profiles.example.yaml)에 있습니다. `--runtime-profile`을 지정하면 자동 규칙보다 직접 선택을 우선 적용합니다.

```bash
# backend/ 디렉터리. 텍스트 작업과 CLI 분배를 임시 DB에서 검증
uv run --no-sync python -B -m unittest discover -s tests -p test_runtime_dispatch.py -v

# 이미 등록한 테스트 명령 UUID로 직접 선택 또는 프로젝트 규칙에 따른 자동 선택
uv run --no-sync python -B -m app.tasks.unified_worker --runtime-task-id "$TASK_ID" --runtime-profile existing-api
uv run --no-sync python -B -m app.tasks.unified_worker --runtime-task-id "$CLI_TASK_ID" --runtime-auto --runtime-capability workspace_read
```

구독 CLI 분기는 `AGENT_SERVER_RUNTIME_PORT`와 `AGENT_SERVER_RUNTIME_TOKEN`에 설정한 루프백 실행기만 호출합니다. 인증된 연결에서 `/internal/runtime/readiness`, `/internal/runtime/execute`, `/internal/runtime/cancel`을 순서에 맞춰 사용합니다. 준비 상태 응답은 로그인 방식, 유료 구독, 추가 크레딧 차단, 사용 가능한 포함량과 확인 시각을 포함합니다. 실행 응답에는 요청과 동일한 시도 ID가 필요하며 취소 확인은 `{"stopped": true}`로 받습니다. 동봉된 P1 샘플 서버는 `/internal/runs`를 제공하며, 위 통합 테스트에서는 구독 엔드포인트를 제공하는 로컬 모의 실행기를 사용합니다. 실제 Codex 구독 계정의 Linux 검증과 Antigravity 연결은 후속 검증 범위입니다.
