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
