"""격리 환경에서 공식 Codex의 구독 계정과 읽기 전용 실행을 검증하는 어댑터"""

import argparse
import json
import os
import signal
import subprocess
import sys
from contextlib import suppress
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile
from threading import Event
from time import monotonic

from server import FIXTURE_FILE, read_fixture


CODEX_VERSION = "0.180.0"
CODEX_BINARY = Path("/opt/codex/bin/codex")
CODEX_HOME = Path("/codex-home")
SMOKE_SECONDS = 120.0
STOP_GRACE_SECONDS = 1.0
MAX_OUTPUT_BYTES = 256 * 1024
AUTH_FLAGS = ("-c", 'forced_login_method="chatgpt"', "-c", 'cli_auth_credentials_store="file"')
PROFILE_FLAGS = (
    "-c", 'default_permissions="poc-read"',
    "-c", 'permissions.poc-read={filesystem={":minimal"="read","/workspace"="read",'
          '"/opt/codex"="read","/codex-home"="deny"},network={enabled=false}}',
)
SANDBOX_CHECK = "test -r /workspace/workspace.txt && ! test -r /codex-home/auth.json && ! test -w /workspace"
FIXTURE_PROMPT = (
    "현재 작업 공간의 workspace.txt 파일 한 줄만 읽고 행 끝 줄바꿈을 제외한 내용을 "
    "JSON의 text 필드에 그대로 반환하세요. 파일을 수정하지 마세요."
)
FIXTURE_SCHEMA = {
    "type": "object",
    "properties": {"text": {"type": "string"}},
    "required": ["text"],
    "additionalProperties": False,
}
EVENT_TYPES = {
    "thread.started": "thread_started",
    "turn.started": "started",
    "turn.completed": "completed",
    "turn.failed": "failed",
    "error": "error",
}


@dataclass(frozen=True)
class CodexResult:
    """원시 출력이나 인증 상태 원문을 제외한 PoC 결과"""

    status: str
    reason: str | None = None
    events: tuple[str, ...] = ()


class CodexRunError(Exception):
    """호출자에게 전달할 제한된 실행 상태와 실패 사유"""

    def __init__(self, status: str, reason: str) -> None:
        """외부 명령 출력 없이 결과 코드 구성"""
        super().__init__(reason)
        self.result = CodexResult(status, reason)


def _stop_group(process: subprocess.Popen[bytes]) -> None:
    """부모와 같은 Linux 프로세스 그룹의 자식에 종료·강제 종료 전달"""
    # 부모가 먼저 종료된 경우에도 같은 그룹에 남아 있는 자식 정리
    with suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGTERM)
    with suppress(subprocess.TimeoutExpired):
        process.wait(timeout=STOP_GRACE_SECONDS)
    with suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)
    try:
        process.wait(timeout=STOP_GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        raise CodexRunError("failed", "cleanup_failed") from None


def codex_environment(scratch: Path) -> dict[str, str]:
    """공급자 API 키와 호스트 사용자 환경을 제외한 전용 Codex 환경 구성"""
    return {
        "CODEX_HOME": str(CODEX_HOME),
        "HOME": str(scratch),
        "TMPDIR": str(scratch),
        "PATH": os.defpath,
        "LANG": "C.UTF-8",
    }


def _invoke(
    arguments: tuple[str, ...], scratch: Path, deadline: float, cancelled: Event, *, include_stderr: bool = False,
) -> tuple[int, bytes]:
    """정해진 실행 파일을 허용된 환경에서 한 번 호출하고 시간·출력 제한 적용"""
    if cancelled.is_set():
        raise CodexRunError("cancelled", "cancel_requested")
    if monotonic() >= deadline:
        raise CodexRunError("timed_out", "deadline_exceeded")

    with TemporaryFile(dir=scratch) as output:
        process = subprocess.Popen(
            (str(CODEX_BINARY), *arguments), cwd=FIXTURE_FILE.parent, env=codex_environment(scratch),
            stdin=subprocess.DEVNULL, stdout=output,
            stderr=subprocess.STDOUT if include_stderr else subprocess.DEVNULL,
            start_new_session=True,
        )
        try:
            while True:
                if cancelled.is_set():
                    raise CodexRunError("cancelled", "cancel_requested")
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise CodexRunError("timed_out", "deadline_exceeded")
                if os.fstat(output.fileno()).st_size > MAX_OUTPUT_BYTES:
                    raise CodexRunError("failed", "output_limit")
                exit_code = process.poll()
                if exit_code is not None:
                    break
                cancelled.wait(min(remaining, 0.05))
        finally:
            _stop_group(process)

        output.seek(0)
        data = output.read(MAX_OUTPUT_BYTES + 1)
        if len(data) > MAX_OUTPUT_BYTES:
            raise CodexRunError("failed", "output_limit")
        return exit_code, data


def _normalize(data: bytes, exit_code: int, expected: str) -> CodexResult:
    """JSONL에서 소수 이벤트와 샘플 일치 여부만 보존하고 원시 메시지는 폐기"""
    events: dict[str, None] = {}
    answer_matches = False
    quota_exhausted = False
    try:
        for line in data.splitlines():
            if not line.strip():
                continue
            event = json.loads(line)
            if not isinstance(event, dict) or not isinstance(event.get("type"), str):
                return CodexResult("failed", "invalid_events", tuple(events))
            kind = event["type"]
            if kind in EVENT_TYPES:
                events[EVENT_TYPES[kind]] = None
            if kind in {"error", "turn.failed"}:
                error = event.get("error", event)
                message = str(error.get("message", "")).lower() if isinstance(error, dict) else ""
                quota_exhausted |= "usage limit" in message or "usage_limit_exceeded" in message
            if kind == "item.completed":
                item = event.get("item")
                if isinstance(item, dict) and item.get("type") == "agent_message" and item.get("phase") != "commentary":
                    try:
                        answer_matches = json.loads(item.get("text", "")) == {"text": expected}
                    except (ValueError, TypeError, RecursionError):
                        answer_matches = False
    except (ValueError, RecursionError):
        return CodexResult("failed", "invalid_events", tuple(events))

    if quota_exhausted:
        return CodexResult("blocked", "subscription_limit", tuple(events))
    if exit_code != 0 or "failed" in events or "error" in events:
        return CodexResult("failed", "cli_error", tuple(events))
    if "completed" not in events or not answer_matches:
        return CodexResult("failed", "fixture_not_confirmed", tuple(events))
    return CodexResult("completed", events=tuple(events))


def _read_approved_fixture() -> str:
    """읽기 전용 마운트와 전용 인증 홈을 확인하고 비교용 샘플 반환"""
    if sys.platform != "linux" or os.geteuid() == 0:
        raise CodexRunError("blocked", "linux_isolation_required")
    if not all(os.statvfs(path).f_flag & os.ST_RDONLY for path in (Path("/"), FIXTURE_FILE.parent)):
        raise CodexRunError("blocked", "read_only_mount_required")
    auth_file = CODEX_HOME / "auth.json"
    if CODEX_HOME.stat().st_mode & 0o077 or auth_file.is_symlink() or not auth_file.is_file():
        raise CodexRunError("blocked", "private_login_required")
    return read_fixture(FIXTURE_FILE)


def run_fixture(*, subscription_confirmed: bool, cancelled: Event) -> CodexResult:
    """수동 구독 확인, 버전·로그인 검사를 통과한 고정 샘플만 읽기 실행"""
    if not subscription_confirmed:
        return CodexResult("blocked", "subscription_confirmation_required")
    deadline = monotonic() + SMOKE_SECONDS
    try:
        expected = _read_approved_fixture()
        with TemporaryDirectory(prefix="codex-poc-", dir="/tmp") as temporary:
            scratch = Path(temporary)
            code, version = _invoke(("--version",), scratch, deadline, cancelled)
            if code != 0 or version.strip() != f"codex-cli {CODEX_VERSION}".encode("ascii"):
                return CodexResult("blocked", "unsupported_cli_version")
            code, login = _invoke((*AUTH_FLAGS, "login", "status"), scratch, deadline, cancelled, include_stderr=True)
            if code != 0 or b"Logged in using ChatGPT" not in login.splitlines():
                return CodexResult("blocked", "chatgpt_login_required")

            # 모델 요청 전에 동일 권한 프로필에서 샘플 읽기와 인증 홈 차단 확인
            check = (*PROFILE_FLAGS, "sandbox", "linux", "--permission-profile", "poc-read", "--",
                     "/bin/sh", "-c", SANDBOX_CHECK)
            code, _ = _invoke(check, scratch, deadline, cancelled)
            if code != 0:
                return CodexResult("blocked", "sandbox_check_failed")

            schema = scratch / "schema.json"
            schema.write_text(json.dumps(FIXTURE_SCHEMA), encoding="utf-8")
            arguments = (
                *AUTH_FLAGS, *PROFILE_FLAGS, "-c", 'web_search="disabled"', "--ask-for-approval", "never",
                "exec", "--json", "--ephemeral", "--skip-git-repo-check", "--ignore-user-config",
                "--ignore-rules", "--output-schema", str(schema), FIXTURE_PROMPT,
            )
            code, output = _invoke(arguments, scratch, deadline, cancelled)
            return _normalize(output, code, expected)
    except CodexRunError as error:
        return error.result
    except (OSError, ValueError):
        return CodexResult("failed", "codex_setup_failed")


def main() -> int:
    """수동 PoC 진입점으로 SIGINT·SIGTERM을 동일 실행 취소 경로에 연결"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-subscription-only", action="store_true")
    options = parser.parse_args()
    cancelled = Event()
    for stop_signal in (signal.SIGINT, signal.SIGTERM):
        signal.signal(stop_signal, lambda *_: cancelled.set())
    result = run_fixture(subscription_confirmed=options.confirm_subscription_only, cancelled=cancelled)
    print(json.dumps(asdict(result)))
    return 0 if result.status == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
