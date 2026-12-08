# Intel 미니 PC 배포

Intel N95 미니 PC에서 `linux/amd64` 컨테이너를 실행하는 구성입니다. 서버에서 Docker Engine과 Compose 플러그인을 사용할 수 있어야 합니다. `uname -m`이 `x86_64`인지 확인합니다.

Nginx가 프런트엔드 정적 파일을 제공하고 `/api/`와 SSE를 FastAPI로 전달합니다. API와 워커는 같은 백엔드 이미지를 사용합니다. 처음 기동할 때는 Alembic 마이그레이션이 끝난 뒤 API와 워커가 시작됩니다.

외부 요청은 같은 미니 PC의 공용 `cloudflared` 컨테이너를 통해 들어옵니다. 오피스 Compose에서는 `web`(Nginx) 서비스만 공용 네트워크에 연결합니다. `8080`과 `8081`은 Nginx 컨테이너의 내부 포트입니다.

## 서버에 설정 준비

저장소의 루트에서 아래 명령을 실행합니다. 기존 `.env`와 `repos.yaml`이 있으면 그대로 사용합니다.

```bash
mkdir -p data secrets
test -f .env || cp .env.example .env
test -f config/repos.yaml || cp config/repos.example.yaml config/repos.yaml
chmod 700 data secrets
chmod 600 .env
```

- `.env`의 `OFFICE_UID`, `OFFICE_GID`는 파일을 관리하는 서버 계정의 `id -u`, `id -g` 출력과 맞춥니다. 해당 계정에 `data/`, `config/`, `secrets/` 쓰기 권한이 필요합니다.
- 공용 `cloudflared`와 공유할 실제 Docker 네트워크 이름은 `compose.yaml`의 `networks.tunnel.name`에 설정합니다. 현재 설정은 `cloudflare-tunnel-net`입니다.
- `.env`에 GitHub App ID, Client ID, Client Secret, 관리자 숫자 ID를 입력합니다. `GITHUB_AUTH_REDIRECT_URI`에는 GitHub App에 등록한 운영 HTTPS 콜백(`https://office.example.com/api/auth/github/callback`)을 넣습니다. Compose에서 운영 인증 모드를 적용합니다.
- `config/repos.yaml`에 저장소와 GitHub App 설치 정보를 설정합니다. GitHub App 개인 키는 `secrets/github-app.pem`에 두고 `chmod 600 secrets/github-app.pem`으로 접근 권한을 설정합니다.
- 운영에 사용할 LLM 키가 이미 있으면 `secrets/providers.env`에 넣고 `chmod 600 secrets/providers.env`을 적용합니다. 워커를 실행할 역할의 주 모델에 키가 필요합니다. 역할별 모델 설정이 없으면 기본값으로 NVIDIA를 사용합니다.
- `config/agents.yaml`, `config/scheduler.yaml`, `config/providers.yaml`을 개발 환경에서 사용 중이라면 운영에 사용할 설정을 준비합니다. 역할 ID를 커스텀한 경우 Compose의 `command_worker --role` 서비스도 맞춰야 합니다.

## 공용 cloudflared 네트워크 연결

같은 Docker 호스트에서 공용 네트워크를 처음 만들 때만 `docker network create cloudflare-tunnel-net`을 실행합니다. 이미 사용할 네트워크가 있으면 그 이름을 두 Compose 설정에서 사용합니다. [Docker Compose 외부 네트워크 문서](https://docs.docker.com/compose/how-tos/networking/#use-an-existing-external-network)

공용 `cloudflared`를 관리하는 **별도 Compose 파일**의 해당 서비스에 `tunnel` 네트워크를 추가합니다. 아래는 네트워크 설정을 합치는 예시입니다. 기존 네트워크와 Tunnel 설정을 함께 유지합니다.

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

공용 Tunnel에 아래 두 호스트를 등록합니다. 오피스 전체에 Cloudflare Access 애플리케이션을 적용하고, 그 호스트의 **Protect with Access**를 켭니다. 외부 브라우저는 Access를 통과한 뒤 GitHub로 로그인합니다. [Cloudflare 원본 설정](https://developers.cloudflare.com/tunnel/reference/origin-parameters/#access-settings)

| 공개 호스트 예시 | Tunnel 원본 URL | 접근 방식 |
| --- | --- | --- |
| `office.example.com` | `http://pixel-agent-office-web:8080` | Cloudflare Access와 관리자 GitHub 로그인 |
| `webhook.example.com` | `http://pixel-agent-office-web:8081` | GitHub 요청 서명 |

웹훅 호스트는 `POST /api/webhooks/github`만 전달합니다. GitHub App에 `https://webhook.example.com/api/webhooks/github`를 등록하고 양쪽에 같은 `GITHUB_WEBHOOK_SECRET`을 설정합니다.

## 빌드와 기동

```bash
docker compose config --quiet
docker compose build
docker compose up -d
docker compose ps -a
docker compose exec -T web wget -qO- http://127.0.0.1:8080/api/health
```

`migrate`는 성공하면 `Exited (0)`으로 표시됩니다. API 상태 확인 결과는 `{"status":"ok"}`입니다. PR 리뷰와 역할별 명령은 각 워커가 가져가고, 예약 리서치는 `researcher-worker`가 등록하고 실행합니다.

관리자 화면에서 키를 처음 등록하려면 `docker compose up -d web`으로 웹과 API를 먼저 시작합니다. 운영 도메인에서 키와 역할별 모델을 저장하고 `docker compose up -d`로 워커를 시작합니다.

## 업데이트와 데이터 유지

실행 중인 작업이 끝난 것을 확인한 후 새 소스로 업데이트합니다. 이미지부터 만들어 놓고 기존 서비스를 정지하면, 새 마이그레이션 실행 중에 이전 워커가 DB에 접근하는 일을 피할 수 있습니다.

```bash
docker compose build --pull && docker compose stop && docker compose up -d
docker compose ps -a
```

SQLite와 작업 기록은 `data/`, 역할·저장소·공급자 설정은 `config/`, API 키는 `secrets/providers.env`에 저장됩니다. API와 워커가 새 컨테이너로 교체돼도 호스트의 같은 디렉터리를 사용합니다. API가 키 파일을 교체하면 워커는 새 요청에서 최신 키를 읽습니다. GitHub 로그인 세션은 API 메모리에 보관하므로 API 재시작 후에는 GitHub에 다시 로그인합니다.
