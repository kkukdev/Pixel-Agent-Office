# 수동 백업과 복원

Linux 배포 서버에서 SQLite 작업 기록과 운영 설정을 같은 시점으로 백업합니다. 운영자가 [Compose 구성](../../compose.yaml)이 있는 디렉터리에서 명령을 직접 실행합니다. Bash, Git, GNU tar·coreutils, `sqlite3` 모듈을 포함한 Python 3가 필요합니다. Compose의 바인드 마운트 경로를 바꿨다면 아래 파일 경로도 맞춥니다.

| 백업 대상 | 내용 |
| --- | --- |
| `data/pixel-agent-office.sqlite` | 작업·상태 이력·승인·예약·리뷰 게시 기록 |
| `data/artifacts/` | Workspace diff와 Preview 리포트. SQLite의 산출물 메타데이터와 함께 복원 |
| `config/` | 저장소, 역할·좌석, 스케줄러, 공급자와 모델 설정, 선택적 런타임 프로필 |
| `.env`, `secrets/` | 배포 환경 변수, GitHub App 개인 키, 모델 API 키 |
| `git-revision` | 복원할 소스 커밋 SHA |

백업 파일은 암호화되지 않으며 운영 자격 증명과 작업 결과를 담습니다. 접근 권한을 운영 계정으로 제한하고, 서버 밖에 보관할 때는 암호화된 저장소를 사용합니다. Cloudflare Tunnel·Access와 GitHub App 설치·웹훅 설정은 각 서비스에서 별도로 관리합니다. API가 메모리에 보관한 로그인 세션은 재기동 뒤 GitHub에 다시 로그인해 갱신합니다.

## 백업 만들기

아래 표준 백업 명령은 P5-01의 `data/workspaces/`를 포함하지 않습니다. Workspace를 활성화한 프로젝트에서 봉인본을 보존하려면 API와 워커를 정지한 뒤 프로젝트·작업 폴더 아래 `sealed/`만 승인된 저장소 자료로 별도 보관합니다. 복원 시 동일한 프로젝트·작업 경로와 서비스 계정 권한을 적용하고 Workspace 조회로 커밋·체크섬을 확인합니다. `.prepare-*`, `.read-*`와 잠금 파일은 복원 대상에서 제외합니다. [Workspace 운영 범위](DEPLOYMENT_GUIDE.md#프로젝트-workspace-checkout)

산출물을 복원하여 내려받으려면 해당 산출물의 원본 봉인본과 diff 비교 기준도 함께 보관합니다. 보관 기간은 원래 발행 시각을 기준으로 유지됩니다. 운영 DB에서 만료된 파일도 백업에 남을 수 있으므로 백업 파일 자체의 보관 기간과 접근 권한은 별도로 관리합니다. [산출물 보관 정책](DEPLOYMENT_GUIDE.md#workspace-산출물과-보관)

실제 배포에 사용한 소스 커밋과 배포 디렉터리의 `git rev-parse HEAD`가 같은지 확인합니다. 실행 중인 작업을 마치고 새 작업 요청을 잠시 보류한 뒤, 파일을 소유한 운영 계정으로 아래 명령을 실행합니다. Docker에 `sudo`가 필요한 서버는 `docker compose` 명령에만 `sudo`를 붙입니다. 오피스 접속과 워커 실행은 백업하는 동안 잠시 중단됩니다.

```bash
(
  set -euo pipefail
  umask 077
  backup_root="$HOME/pixel-agent-office-backups"

  test -f compose.yaml
  test -s .env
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
        # 백업 파일만 단일 DB로 보관할 수 있도록 복사본의 저널 모드 정리
        if snapshot.execute("PRAGMA journal_mode=DELETE").fetchone() != ("delete",):
            raise SystemExit("백업 DB를 단일 파일로 정리할 수 없습니다.")
PY

  payloads=(.env config secrets)
  if [[ -d data/artifacts ]]; then
    payloads+=(data/artifacts)
  fi
  tar --exclude='data/artifacts/*.pending' -czf "$snapshot/snapshot.tar.gz" \
    -C "$snapshot" data/pixel-agent-office.sqlite git-revision \
    -C "$PWD" "${payloads[@]}"
  rm -- "$snapshot/data/pixel-agent-office.sqlite" "$snapshot/git-revision"
  rmdir "$snapshot/data"
  (cd "$snapshot" && sha256sum snapshot.tar.gz > SHA256SUMS)

  backup_dir="$backup_root/$(date -u +%Y%m%dT%H%M%SZ)-${snapshot##*.}"
  mv -T -- "$snapshot" "$backup_dir"
  printf '백업 경로 %s\n' "$backup_dir"
)
```

Compose를 중지해 API와 워커의 DB·설정 쓰기를 함께 멈춥니다. 애플리케이션은 SQLite WAL 모드를 사용하므로 커밋된 데이터가 `-wal`에 남을 수 있습니다. SQLite 백업 API가 WAL에 남은 커밋까지 읽어 일관된 복사본을 만듭니다. 백업본은 저널을 정리해 `snapshot.tar.gz` 안에 단일 DB 파일로 저장합니다. 운영용 연결은 기동 시 WAL을 설정합니다. [DB 연결 설정](../../backend/app/core/database.py) · [SQLite 백업 API](https://docs.python.org/3/library/sqlite3.html#sqlite3.Connection.backup) · [SQLite WAL](https://www.sqlite.org/wal.html)

백업에 성공하면 출력 경로에 `snapshot.tar.gz`와 `SHA256SUMS`가 생성됩니다. 평상시 백업을 마친 뒤에는 `docker compose up -d web`으로 웹과 API를 기동하고, 이전에 워커가 실행 중이었다면 `docker compose up -d worker`로 재개합니다. 백업이 중지 단계 이후 실패해도 `docker compose ps -a`로 상태를 확인한 뒤 필요한 서비스를 재기동합니다. 업데이트나 운영 전환을 바로 이어가면 기존 서비스 재기동을 보류합니다.

Alembic `0021`의 런타임 실행과 이벤트는 동일한 SQLite 파일에 보관되므로 같은 백업에 포함됩니다. 실행 이력이 있는 데이터베이스는 이력 손실을 막기 위해 `0021` 다운그레이드를 중단합니다. 이전 소스와 스키마로 돌아갈 때는 해당 시점의 백업과 작업 기록 범위를 먼저 확인합니다. [런타임 마이그레이션](../../backend/migrations/versions/0021_create_runtime_runs_and_events.py)

Alembic `0023`의 PM 스냅샷 참조·단계 산출물 요약·인계 메시지도 같은 SQLite 백업에 포함됩니다. 스냅샷을 고정한 PM 요청이 등록된 DB는 기록 손실을 방지하기 위해 `0022`로의 다운그레이드를 거절합니다. `config/runtime-profiles.yaml`의 프로젝트 규칙도 같은 시점에 보관합니다. DB의 스냅샷 값은 참조 식별자이며 저장소 파일은 별도 위치에서 관리합니다. [PM 인계 마이그레이션](../../backend/migrations/versions/0023_create_pm_handoffs.py)

Alembic `0024`부터는 PM QA의 전송 승인 자료, 판정 및 사용자 결정도 같은 백업에 포함됩니다. QA를 요청한 계획이 존재하면 `0023`으로의 다운그레이드가 중단됩니다. [PM QA 마이그레이션](../../backend/migrations/versions/0024_create_pm_snapshot_qa.py)

Alembic `0027`의 Preview 콘솔 단계와 진단 코드도 SQLite에 보관됩니다. 각 실행의 전문 출력은 백업에 포함되지 않습니다. [Preview 콘솔 마이그레이션](../../backend/migrations/versions/0027_create_preview_console_events.py)

## 별도 디렉터리에서 시험 복원

`backup_dir`를 신뢰할 수 있는 백업의 출력 경로로 바꿉니다. 체크섬을 먼저 확인한 뒤 생성한 새 디렉터리에 압축을 풀고 SQLite를 읽기 전용으로 검사합니다. 운영 예약 실행이나 GitHub 리뷰 게시를 피하기 위해 시험 복원은 파일 검증까지만 수행합니다.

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
from hashlib import sha256
from pathlib import Path
from time import time
from uuid import UUID

source = Path(sys.argv[1]).resolve(strict=True).as_uri() + "?mode=ro"
artifact_dir = Path(sys.argv[1]).resolve().parent / "artifacts"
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
    if database.execute("SELECT 1 FROM sqlite_master WHERE name = 'workspace_artifacts'").fetchone():
        rows = database.execute("""
            SELECT artifact_id, size_bytes, sha256 FROM workspace_artifacts WHERE expires_at > ?
        """, (int(time()),)).fetchall()
        for artifact_id, size, digest in rows:
            if str(UUID(artifact_id)) != artifact_id:
                raise SystemExit("산출물 식별자를 확인해 주세요.")
            payload = artifact_dir / f"{artifact_id}.blob"
            if not 0 <= size <= 1048576 or payload.is_symlink() or not payload.is_file() or payload.stat().st_size != size:
                raise SystemExit("보관 산출물의 크기 또는 파일을 확인해 주세요.")
            if sha256(payload.read_bytes()).hexdigest() != digest:
                raise SystemExit("보관 산출물 체크섬 불일치")
        print("유효 산출물 무결성 확인", len(rows))
PY
  printf '시험 복원 경로 %s\n' "$restore_dir"
)
```

체크섬이 `OK`이고 Alembic 버전과 테이블별 건수가 출력되는지 확인합니다. 백업 전에 기록해 둔 작업·승인·리서치 예약의 건수나 식별자를 복원본과 대조합니다. 사용 이력이 없는 기능의 건수는 `0`일 수 있습니다. 시험이 끝나면 경로를 확인하고 자격 증명이 들어 있는 시험 복사본을 삭제합니다.

## 운영 복원에 적용하기

1. 운영 전환 전에 새 작업과 웹훅 전달을 잠시 보류합니다. 기존 서버를 읽을 수 있다면 현재 DB·설정을 별도 백업한 뒤 기존 API와 워커를 정지 상태로 둡니다. 시험 복원 검사를 통과한 백업을 선택하고, 해당 백업 시점 이후 작업·설정 변경이 빠지는 범위를 확인합니다.
2. 운영자가 새 배포 디렉터리에 `git-revision`에 기록된 소스를 체크아웃합니다. 빈 `data/`에는 시험 복원본의 `data/pixel-agent-office.sqlite`만 복사합니다. 이전 운영 DB의 `-wal`이나 `-shm`은 복원본에 섞이지 않게 합니다. 같은 백업의 `config/`, `secrets/`, `.env`를 가져오고 `OFFICE_UID`·`OFFICE_GID`와 디렉터리 쓰기 권한을 복원 호스트의 운영 계정에 맞춥니다. 호스트 이름이 바뀌면 GitHub App Redirect URI와 Cloudflare 호스트·Access 설정을 [배포 가이드](DEPLOYMENT_GUIDE.md)에 따라 맞춥니다.
3. 같은 Docker 호스트에서 전환한다면 기존 배포 디렉터리에서 `docker compose down`으로 기존 컨테이너를 내린 뒤 새 디렉터리에서 기동합니다. 공용 Tunnel과 기존 배포 디렉터리는 전환 확인이 끝날 때까지 보관합니다.
4. 새 배포 디렉터리에서 `docker compose config --quiet`, `docker compose build`, `docker compose up -d web`을 순서대로 실행합니다. `docker compose ps -a`로 마이그레이션 완료와 API 헬스체크를 확인하고 관리자 로그인, 작업·승인·예약 내역을 복원 기록과 대조합니다.
5. 백업 당시 대기·실행 중이던 작업과 백업 이후 실행분의 실제 GitHub 게시 및 예약 실행 이력을 확인합니다. DB 복원과 외부 시스템의 기록은 별개입니다. 중복 실행 위험을 확인한 뒤 `docker compose up -d worker`로 워커를 재개하고 웹훅 전달을 다시 엽니다.

## 복원 검증 범위

합성 WAL DB에서 백업 시점에 커밋됐지만 메인 파일에는 기록되지 않은 행과 한글 결과가 복원됐습니다. 백업 이후에 추가한 행은 복원본에서 제외됐고, 체크섬 대조는 변경된 아카이브를 거부했습니다. 압축 해제한 복원본에서 SQLite 무결성·외래 키 검사, 시험용 Alembic 버전, 테이블별 건수와 설정 파일을 대조했습니다. 실제 Compose 기동과 운영 전환은 운영 환경에서 별도로 확인합니다.
