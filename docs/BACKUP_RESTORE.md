# 수동 백업과 복원

Linux 배포 서버에서 SQLite 작업 기록과 운영 설정을 같은 시점으로 백업합니다. 기본 `compose.yaml`의 경로를 기준으로 하며 Bash, Git, `tar`, `sha256sum`, `sqlite3` 모듈을 포함한 Python 3가 필요합니다. Compose에서 마운트 경로를 바꿨다면 명령의 파일 경로도 맞춥니다.

| 백업 대상 | 내용 |
| --- | --- |
| `data/pixel-agent-office.sqlite` | 작업·상태 이력·승인·예약·리뷰 게시 기록 |
| `config/` | 저장소, 역할·좌석, 스케줄러, 공급자와 모델 설정 |
| `.env`, `secrets/` | 배포 환경 변수, GitHub App 개인 키, 모델 API 키 |
| `git-revision` | 복원할 소스 커밋 SHA |

백업 파일은 암호화되지 않으며 운영 자격 증명과 작업 결과를 담습니다. 접근 권한을 운영 계정으로 제한하고, 서버 밖에 보관할 때는 암호화된 저장소를 사용합니다. 공용 Cloudflare Tunnel과 Access 설정은 Cloudflare에서 별도로 관리합니다.

## 백업 만들기

실행 중인 작업이 끝날 때까지 기다린 뒤, 배포 저장소에서 파일을 소유한 운영 계정으로 아래 명령을 실행합니다. Docker에 `sudo`가 필요한 서버는 `docker compose` 명령에만 `sudo`를 붙입니다. 백업하는 동안 오피스 접속과 워커 실행이 잠시 중단되므로, 서비스 재기동이나 운영 설정 변경은 백업을 마친 뒤에 합니다.

```bash
(
  set -euo pipefail
  umask 077
  backup_root="$HOME/pixel-agent-office-backups"

  test -f compose.yaml
  test -f .env
  test -s data/pixel-agent-office.sqlite
  test -d config
  test -d secrets
  python3 -c 'import sqlite3'
  install -d -m 700 "$backup_root"
  snapshot=$(mktemp -d "$backup_root/.snapshot.XXXXXXXX")
  trap 'rm -rf -- "$snapshot"' EXIT
  mkdir "$snapshot/data"
  git rev-parse HEAD > "$snapshot/git-revision"

  docker compose stop
  running=$(docker compose ps --status running --services)
  if [[ -n "$running" ]]; then
    echo '중지되지 않은 오피스 서비스가 있습니다.' >&2
    exit 1
  fi

  python3 - data/pixel-agent-office.sqlite "$snapshot/data/pixel-agent-office.sqlite" <<'PY'
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

source = Path(sys.argv[1]).resolve(strict=True).as_uri() + "?mode=ro"
with closing(sqlite3.connect(source, uri=True)) as database:
    with closing(sqlite3.connect(sys.argv[2])) as snapshot:
        database.backup(snapshot)
PY

  tar -czf "$snapshot/snapshot.tar.gz" \
    -C "$snapshot" data/pixel-agent-office.sqlite git-revision \
    -C "$PWD" .env config secrets
  rm -- "$snapshot/data/pixel-agent-office.sqlite" "$snapshot/git-revision"
  rmdir "$snapshot/data"
  (cd "$snapshot" && sha256sum snapshot.tar.gz > SHA256SUMS)

  backup_dir="$backup_root/$(date -u +%Y%m%dT%H%M%SZ)-${snapshot##*.}"
  mv -T -- "$snapshot" "$backup_dir"
  printf '백업 경로 %s\n' "$backup_dir"
)
```

API와 워커를 멈춰 DB와 설정이 같은 시점으로 남도록 합니다. SQLite 파일은 Python의 SQLite 백업 API로 생성합니다. 성공하면 출력한 디렉터리에 `snapshot.tar.gz`와 `SHA256SUMS`가 남습니다. [SQLite 백업 API](https://docs.python.org/3/library/sqlite3.html#sqlite3.Connection.backup) · [Docker Compose 서비스 중지](https://docs.docker.com/reference/cli/docker/compose/stop/)

백업이 끝나면 `docker compose up -d`로 평소 실행하던 서비스를 다시 시작합니다. 백업 명령이 서비스 중지 이후 실패한 경우도 `docker compose ps -a`로 상태를 확인한 뒤 재기동합니다.

## 별도 디렉터리에서 시험 복원

`backup_dir`를 백업 명령이 출력한 경로로 바꿉니다. 이 단계에서는 새 디렉터리에만 파일을 풀고 SQLite를 읽기 전용으로 검사합니다. 시험 복사본의 워커와 웹 서비스는 기동하지 않습니다. 운영 예약 실행이나 GitHub 리뷰 재게시를 피하기 위해서입니다.

```bash
backup_dir='/절대/경로/백업-디렉터리'
(
  set -euo pipefail
  umask 077
  (cd "$backup_dir" && sha256sum --check SHA256SUMS)
  restore_dir=$(mktemp -d "$HOME/pixel-agent-office-restore.XXXXXXXX")
  tar --no-same-owner --no-same-permissions -xzf "$backup_dir/snapshot.tar.gz" -C "$restore_dir"

  test -s "$restore_dir/.env"
  test -d "$restore_dir/config"
  test -d "$restore_dir/secrets"
  test -s "$restore_dir/git-revision"
  python3 - "$restore_dir/data/pixel-agent-office.sqlite" <<'PY'
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

source = Path(sys.argv[1]).resolve(strict=True).as_uri() + "?mode=ro"
with closing(sqlite3.connect(source, uri=True)) as database:
    if database.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise SystemExit("SQLite 무결성 검사 실패")
    if database.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise SystemExit("SQLite 외래 키 검사 실패")
    revision = database.execute("SELECT version_num FROM alembic_version").fetchone()
    if revision is None:
        raise SystemExit("DB 마이그레이션 버전을 확인할 수 없습니다.")
    print("Alembic 버전", revision[0])
    for table in (
        "tasks", "task_status_history", "permission_requests", "change_requests",
        "research_schedules", "research_schedule_runs", "github_review_publications",
    ):
        print(table, database.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
PY
  printf '시험 복원 경로 %s\n' "$restore_dir"
)
```

체크섬이 `OK`이고 Alembic 버전과 테이블별 건수가 출력되는지 확인합니다. 백업 전에 기록해 둔 작업·승인·리서치 예약의 건수나 식별자를 복원본과 대조합니다. 사용 이력이 없는 기능의 건수는 `0`일 수 있습니다. 시험이 끝나면 경로를 확인하고 자격 증명이 들어 있는 시험 복사본을 삭제합니다.

## 운영 복원에 적용하기

1. 시험 복원 검사를 통과한 백업을 선택합니다. 백업 시점 이후 생성된 작업과 설정 변경은 복원본에 없으므로, 기존 서버를 읽을 수 있다면 먼저 최신 백업을 별도로 남깁니다.
2. 새 배포 디렉터리에 `git-revision`에 기록된 커밋을 체크아웃한 뒤, 시험 복원본의 `data/`, `config/`, `secrets/`, `.env`를 같은 위치에 복사합니다. `.env`의 `OFFICE_UID`·`OFFICE_GID`를 복원 서버의 운영 계정에 맞추고, 해당 계정이 세 디렉터리에 쓸 수 있게 권한을 확인합니다. 호스트 이름이 바뀌면 GitHub App Redirect URI와 Cloudflare 연결도 [배포 가이드](DEPLOYMENT.md)에 따라 맞춥니다.
3. 같은 Docker 호스트에서 전환한다면 기존 배포 디렉터리에서 오피스 Compose를 `docker compose down`으로 내린 뒤 새 디렉터리에서 기동합니다. 기존 디렉터리는 전환 확인이 끝날 때까지 보관합니다. 공용 Tunnel은 계속 실행합니다.
4. 새 배포 디렉터리에서 `docker compose config --quiet`, `docker compose build`, `docker compose up -d web`을 순서대로 실행합니다. 서비스 상태와 관리자 로그인, 작업·승인·예약 내역을 확인합니다. 백업 시점에 대기·실행 중이었던 작업의 실제 GitHub 게시 여부와 예약 실행 여부를 확인한 뒤 `docker compose up -d`로 워커를 시작합니다.
