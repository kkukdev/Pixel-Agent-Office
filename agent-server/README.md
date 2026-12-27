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

구독 CLI 분기는 공급자별로 등록된 루프백 실행기 또는 기존 단일 실행기를 호출합니다. 인증된 연결에서 `/internal/runtime/readiness`, `/internal/runtime/execute`, `/internal/runtime/cancel`을 사용합니다. 준비 상태 응답은 로그인 방식, 유료 구독, 추가 크레딧 차단, 사용 가능한 포함량과 확인 시각을 포함합니다. 실행 응답에는 요청과 동일한 시도 ID가 필요하며 취소 확인은 `{"stopped": true}`로 받습니다. P1 샘플 서버의 `/internal/runs`와 Antigravity 구독 실행기는 각각 별도 Compose로 기동합니다.

### 공급자별 실행기 등록

운영자는 [프로필 예제](../config/runtime-profiles.example.yaml)를 참고해 로컬 `config/runtime-profiles.yaml`의 `runners` 아래에 실행기 ID, 공급자(`codex_cli` 또는 `antigravity_cli`), 루프백 포트를 선언합니다. 예를 들어 `antigravity-local`의 내부 토큰은 API·워커 프로세스의 `AGENT_SERVER_RUNNER_ANTIGRAVITY_LOCAL_TOKEN`에 같은 값으로 설정합니다. 토큰 이름은 실행기 ID의 영문을 대문자로 바꾸고 하이픈을 밑줄로 바꿔 구성합니다. 실행기는 API·워커가 각자 접근할 수 있는 같은 루프백에 있어야 합니다.

`모델 설정 → 런타임 → 구독 실행기`에서 허용 실행기를 등록하거나 변경·해제합니다. 선택은 같은 설정 파일의 `runner_bindings`에 저장됩니다. 공급자의 선택 항목이 생기기 전에는 기존 `AGENT_SERVER_RUNTIME_PORT`·`AGENT_SERVER_RUNTIME_TOKEN` 단일 연결을 계속 사용할 수 있습니다. 등록 해제는 `null`로 저장되어 기존 단일 연결로 자동 복귀하지 않습니다. 기존 단일 연결을 다시 사용하려면 해당 공급자의 `runner_bindings` 항목을 운영자가 제거합니다.

등록된 실행기는 토큰으로 인증한 `POST /internal/runtime/status`의 공급자 식별을 먼저 확인합니다. 빈 JSON 요청은 로그인 상태를 확인하며 `{"check_account":false}`는 공급자 식별만 반환합니다. 인증 상태는 실행 가능 여부와 별개입니다. 실제 실행과 모델 목록은 각 실행기의 기존 계정·구독 정책을 따릅니다. 현재 동봉된 Antigravity 서버는 상태 계약을 지원하고, 기존 단독 Codex PoC의 계정 로그인과 통합 서버 실행은 P4-04의 범위입니다.

## Antigravity CLI 개인 구독 읽기 PoC

[Antigravity PoC Compose](compose.antigravity.yaml)는 Linux에서 공식 `agy` **1.6.4**를 non-root로 실행하고, 고정 샘플 한 파일만 읽기 전용으로 마운트합니다. 내부 계약은 `workspace_id=poc-fixture`, 샘플 원본 바이트의 SHA-256, 명령 `poc:antigravity-read`, `read-only`가 모두 일치해야 실행합니다. 포트 8080은 같은 네트워크 네임스페이스의 루프백에서 사용합니다.

### 사용자 준비 및 직접 로그인

1. Linux 테스트 호스트에서 [공식 1.6.4 배포 파일](https://github.com/google-antigravity/antigravity-cli/releases/expanded_assets/1.6.4) 중 맞는 아카이브를 받습니다. 다운로드 디렉터리에서 `sha256sum agy_cli_linux_x64.tar.gz` 또는 `sha256sum agy_cli_linux_arm64.tar.gz`로 게시된 체크섬을 확인한 뒤 `tar -xzf <검증한-아카이브> -C <비어-있는-전용-디렉터리>`로 풀고, 패키지 구성물이 함께 있는 `agy` 실행 파일의 디렉터리를 아래에 지정합니다.
2. 저장소 밖에 전용 로그인 홈과 내부 토큰 파일을 준비합니다. Compose의 UID/GID `1000:1000`이 홈을 소유하도록 하고 권한을 `0700`으로 설정합니다. 토큰 파일에는 32~128자 URL-safe 내부 토큰 한 줄을 넣고 실행 UID가 읽을 수 있도록 제한합니다. Google 인증·모델 통신이 제한된 별도 테스트 네트워크를 사용합니다.
3. Linux 호스트의 `agent-server/`에서 이미지를 빌드하고 로그인합니다. 본인의 유료 Google AI Pro·Ultra 플랜과 추가 크레딧 꺼짐을 공식 CLI 화면에서 확인합니다. `/config`에서 `Use AI Credits`를 끄고 전용 홈의 `.gemini/antigravity-cli/settings.json`에 `"useG1Credits": false`가 저장됐는지 확인합니다. 전용 홈에는 테스트에 필요한 공식 로그인 이외의 MCP·플러그인·훅 설정을 넣지 않습니다. [계정 로그인](https://antigravity.google/docs/install/?tab=cli) · [크레딧 설정](https://antigravity.google/docs/plans/)

```bash
export AGENT_SERVER_AGY_PACKAGE=/absolute/path/to/agy-package
export AGENT_SERVER_AGY_HOME=/absolute/path/to/private-agy-home
export AGENT_SERVER_AGY_TOKEN_FILE=/absolute/path/to/internal-token
export AGENT_SERVER_AGY_NETWORK=approved-google-egress-network
docker compose build
docker compose -f compose.antigravity.yaml config --quiet
docker compose -f compose.antigravity.yaml run --rm --entrypoint /opt/agy/agy antigravity-read --version
docker compose -f compose.antigravity.yaml run --rm --entrypoint /opt/agy/agy antigravity-read login --no-browser
```

CLI 메뉴에서 계정과 유료 플랜 확인을 마친 사용자가 아래 명령으로 서버를 시작합니다. `--confirm-subscription-only`는 본인 구독 플랜과 비용 차단에 대한 운영자 확인입니다. 서버는 버전, 로그인 상태, 명시적 크레딧 설정과 선택 모델의 두 포함량 창을 다시 검사합니다. 인식하지 못한 카탈로그나 사용량 응답은 실행 불가로 처리합니다.

```bash
docker compose -f compose.antigravity.yaml run --rm --name pixel-office-antigravity-read antigravity-read --confirm-subscription-only
```

같은 루프백의 백엔드 테스트 환경에서는 [런타임 프로필 예제](../config/runtime-profiles.example.yaml)의 `antigravity.model_id`와 선택적 `effort`를 사용합니다. PoC 모델은 Gemini Helium과 Gemini Neon을 지원하며, 실제 계정에서 확인된 조합의 `--model`·`--effort`만 전달합니다. 강도를 비워 두면 CLI 기본 강도를 사용합니다. 작업 상태에는 원본 JSONL·stderr 대신 샘플 일치 결과나 정규화된 오류를 반영합니다. [공식 CLI 옵션](https://antigravity.google/docs/cli/reference/#command-line-flags) · [스트리밍 응답](https://antigravity.google/docs/cli/headless/#streaming-json)

백엔드는 모델 설정 화면에서 `모델 설정 편집`을 열면 토큰으로 인증한 루프백 `POST /internal/runtime/models`에 빈 JSON 객체를 보냅니다. 실행기는 같은 전용 환경에서 `agy models`를 확인하고, PoC에서 허용하는 모델과 계정이 지원하는 강도만 반환합니다. 목록 조회와 설정 저장에는 모델 호출이 없으며, 저장한 조합의 실행 준비 상태는 기존 인증·포함량 정책으로 다시 확인합니다. [런타임 설정 화면](../docs/architecture/UI_UX_ARCHITECTURE.md#45-정기-리서치-및-모델-설정-관리)

### 테스트 컨테이너 내부 읽기 요청 확인

다른 터미널에서 실행합니다. 이 명령은 모델을 한 번 호출할 수 있으므로 모의 HTTP 검증을 먼저 수행하고 사용자 승인된 최대 3회 범위에서만 실행합니다.

```bash
docker exec -i pixel-office-antigravity-read python -B - <<'PY'
import json
from hashlib import sha256
from http.client import HTTPConnection
from pathlib import Path
from time import time
from uuid import uuid4

profile = {
    "profile_id": "antigravity-read", "runtime": "antigravity_cli",
    "antigravity": {"model_id": "gemini-helium", "effort": "low"},
}
token = Path("/run/secrets/agent_server_runtime_token").read_text().strip()

def post(path, payload):
    """같은 루프백의 인증된 실행기에 요청 한 건 전달"""
    client = HTTPConnection("127.0.0.1", 8080, timeout=125)
    try:
        client.request("POST", path, json.dumps(payload), {
            "Authorization": f"Bearer {token}", "Content-Type": "application/json",
        })
        response = client.getresponse()
        return json.load(response)
    finally:
        client.close()

readiness = post("/internal/runtime/readiness", profile)
assert readiness.get("ready") is True, readiness.get("error_code")
result = post("/internal/runtime/execute", {
    "profile": profile, "instruction": "poc:antigravity-read", "permission_profile": "read-only",
    "workspace": {"workspace_id": "poc-fixture",
                  "snapshot_sha": sha256(Path("/workspace/workspace.txt").read_bytes()).hexdigest()},
    "attempt": {key: str(uuid4()) for key in ("task_id", "run_id", "attempt_id")},
    "deadline": int(time()) + 120,
})
assert result.get("status") == "completed", result.get("error_code")
print("Antigravity 읽기 PoC 완료")
PY
```

서버는 동시에 한 실행만 허용하고 같은 실행 ID의 중복 요청을 차단합니다. 동일 실행의 취소 요청이 오거나 마감 시각에 도달하면 프로세스 그룹을 정리합니다. 실계정 검증을 마치면 `docker stop pixel-office-antigravity-read`로 테스트 서버를 종료합니다.
