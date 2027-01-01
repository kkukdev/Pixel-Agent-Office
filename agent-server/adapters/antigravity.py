"""고정 Antigravity CLI의 유료 구독 확인과 단일 샘플 읽기"""

import json
import os
import re
import signal
import subprocess
import sys
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryFile
from threading import Event
from time import monotonic, time

from server import FIXTURE_FILE, read_fixture


AGY_VERSION = "1.6.4"
AGY_BINARY = Path("/opt/agy/agy")
AGY_HOME = Path("/agy-home")
MAX_OUTPUT_BYTES = 256 * 1024
RUN_SECONDS = 120
MODELS = frozenset({"gemini-helium", "gemini-4-neon"})
EFFORTS = ("low", "medium", "high", "xhigh")
QUOTA_WINDOWS = frozenset({"gemini-weekly", "gemini-5h"})
FIXTURE_PROMPT = "현재 작업 공간의 workspace.txt 한 줄만 읽고 줄바꿈을 제외한 내용을 text 필드로 그대로 반환하세요."
FIXTURE_SCHEMA = {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"], "additionalProperties": False}
SAFE_SETTINGS = {
    "agentMode": "",
    "toolPermission": "request-review",
    "useG1Credits": False,
    "sharedServer": "off",
    "allowNonWorkspaceAccess": False,
    "permissions": {
        "allow": ["read_file(/workspace/workspace.txt)"],
        "deny": [
            "command(*)", "write_file(*)", "read_url(*)", "execute_url(*)", "download_url(*)", "mcp(*)",
            "read_file(/agy-home)", "read_file(/run)", "read_file(/proc)", "read_file(/sys)",
        ],
    },
}
SESSION_FLAGS = ("--no-server", "--settings", json.dumps(SAFE_SETTINGS, separators=(",", ":")))


class AgyError(RuntimeError):
    """CLI 원문을 반환하지 않는 실행 중단 사유"""

    def __init__(self, code: str) -> None:
        """내부 계약의 오류 코드만 보존"""
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class ModelOptions:
    """구독 한도 확인과 실제 모델 호출에 함께 적용하는 선택"""

    model_id: str
    effort: str | None

    @classmethod
    def parse(cls, value: object) -> "ModelOptions":
        """알려진 Gemini 모델과 추론 강도만 별도 CLI 인자로 허용"""
        if not isinstance(value, dict) or set(value) - {"model_id", "effort"}:
            raise AgyError("configuration")
        model, effort = value.get("model_id"), value.get("effort")
        if not isinstance(model, str) or model not in MODELS:
            raise AgyError("configuration")
        if effort is not None and (not isinstance(effort, str) or effort not in EFFORTS):
            raise AgyError("configuration")
        return cls(model, effort)


def check_isolation() -> str:
    """Linux 읽기 전용 마운트와 지정 인증 홈에서 고정 샘플만 허용"""
    if sys.platform != "linux" or os.geteuid() == 0:
        raise AgyError("configuration")
    if not all(os.statvfs(path).f_flag & os.ST_RDONLY for path in (Path("/"), FIXTURE_FILE, AGY_BINARY.parent)):
        raise AgyError("configuration")
    if AGY_HOME.is_symlink() or AGY_HOME.stat().st_uid != os.geteuid() or AGY_HOME.stat().st_mode & 0o077:
        raise AgyError("configuration")
    if not AGY_BINARY.resolve(strict=True).is_relative_to(AGY_BINARY.parent):
        raise AgyError("configuration")
    return read_fixture(FIXTURE_FILE)


def _check_local_settings() -> None:
    """전용 CLI 홈의 비용 차단 명시값과 대체 인증 설정 부재 확인"""
    config_dir = AGY_HOME / ".gemini"
    cli_dir = config_dir / "antigravity-cli"
    settings_file = cli_dir / "settings.json"
    if any(path.is_symlink() for path in (config_dir, cli_dir, settings_file)):
        raise AgyError("configuration")
    if not settings_file.is_file():
        raise AgyError("credits_not_blocked")
    with settings_file.open("rb") as stream:
        settings = json.loads(stream.read(8193))
    if not isinstance(settings, dict):
        raise AgyError("configuration")
    if settings.get("useG1Credits") is not False:
        raise AgyError("credits_not_blocked")
    global_config = config_dir / "config" / "config.json"
    if global_config.is_symlink() or global_config.parent.is_symlink():
        raise AgyError("configuration")
    if global_config.is_file():
        with global_config.open("rb") as stream:
            global_settings = json.loads(stream.read(8193))
        if not isinstance(global_settings, dict) or not isinstance(global_settings.get("userSettings", {}), dict):
            raise AgyError("configuration")
        if global_settings.get("userSettings", {}).get("enableAdc"):
            raise AgyError("authentication")
    if any(settings.get(key) for key in ("modelProvider", "enableAdc", "gcp", "customModelsConfig")):
        raise AgyError("authentication")
    if any(settings.get(key) for key in ("statusLine", "title", "sandboxProxy")):
        raise AgyError("configuration")
    # 독립 PoC 홈에서 Cloud 인증, 사용자 정의 실행 훅·MCP 설정의 상속 차단
    for base in (config_dir, cli_dir):
        for name in ("hooks", "hooks.json", "mcp_config.json", "plugins"):
            entry = base / name
            if entry.is_symlink() or (entry.is_file() and entry.stat().st_size):
                raise AgyError("configuration")
            if entry.is_dir() and any(entry.iterdir()):
                raise AgyError("configuration")


def stop_process(process: subprocess.Popen[bytes]) -> None:
    """같은 Linux 프로세스 그룹을 종료하고 부모 프로세스 회수"""
    try:
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGTERM)
        with suppress(subprocess.TimeoutExpired):
            process.wait(timeout=0.5)
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=0.5)
    except (OSError, subprocess.TimeoutExpired):
        raise AgyError("cleanup_failed") from None


def cli_environment() -> dict[str, str]:
    """전용 인증 홈만 설정하고 API 키와 Office 내부 토큰 상속 차단"""
    return {"HOME": str(AGY_HOME), "TMPDIR": "/tmp", "PATH": os.defpath, "LANG": "C.UTF-8"}


def invoke(arguments: tuple[str, ...], deadline: float, cancelled: Event) -> tuple[int, bytes, bytes]:
    """고정 바이너리의 stdout과 stderr를 제한하며 종료 뒤 자식 그룹 정리"""
    if cancelled.is_set():
        raise AgyError("cancelled")
    if deadline <= monotonic():
        raise AgyError("timeout")
    with TemporaryFile(dir="/tmp") as output, TemporaryFile(dir="/tmp") as errors:
        process = subprocess.Popen(
            (str(AGY_BINARY), *arguments), cwd=FIXTURE_FILE.parent, env=cli_environment(),
            stdin=subprocess.DEVNULL, stdout=output, stderr=errors, start_new_session=True,
        )
        try:
            while process.poll() is None:
                if cancelled.is_set():
                    raise AgyError("cancelled")
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise AgyError("timeout")
                if max(os.fstat(output.fileno()).st_size, os.fstat(errors.fileno()).st_size) > MAX_OUTPUT_BYTES:
                    raise AgyError("invalid_response")
                cancelled.wait(min(remaining, 0.05))
        finally:
            stop_process(process)
        if cancelled.is_set():
            raise AgyError("cancelled")
        if monotonic() >= deadline:
            raise AgyError("timeout")
        output.seek(0)
        errors.seek(0)
        stdout, stderr = output.read(MAX_OUTPUT_BYTES + 1), errors.read(MAX_OUTPUT_BYTES + 1)
        if max(len(stdout), len(stderr)) > MAX_OUTPUT_BYTES:
            raise AgyError("invalid_response")
        return process.returncode, stdout, stderr


def _quota(payload: bytes) -> tuple[bool, int | None]:
    """공식 CLI 응답에서 Gemini 그룹의 주간·5시간 포함량을 함께 확인"""
    try:
        data = json.loads(payload)
        command = data["command"]
        if data["status"] != "SUCCESS" or command["name"] != "usage":
            raise ValueError
        windows = {}
        for group in command["data"]["groups"]:
            for bucket in group["buckets"]:
                name = bucket["id"]
                if name not in QUOTA_WINDOWS:
                    continue
                fraction = bucket["remaining_fraction"]
                if name in windows or bucket.get("disabled") or type(fraction) not in (int, float) or not 0 <= fraction <= 1:
                    raise ValueError
                windows[name] = bucket
        if windows.keys() != QUOTA_WINDOWS:
            raise ValueError
    except (KeyError, TypeError, ValueError, RecursionError):
        raise AgyError("configuration") from None
    now = time()
    exhausted = [row for row in windows.values() if row["remaining_fraction"] == 0]
    if exhausted:
        resets = [_future_reset(row, now) for row in exhausted]
        return False, max(resets) if all(reset is not None for reset in resets) else None
    # 지난 창의 양수 잔여량은 현재 포함량을 증명하지 않음
    if any(_future_reset(row, now) is None for row in windows.values()):
        raise AgyError("configuration")
    return True, None


def _future_reset(bucket: dict, now: float) -> int | None:
    """CLI의 시간대 포함 갱신 시각을 유효한 미래 Unix 초로 변환"""
    try:
        reset = datetime.fromisoformat(bucket["reset_time"])
        if reset.utcoffset() is not None:
            reset_at = int(reset.timestamp())
            return reset_at if now < reset_at <= 253402300799 else None
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        pass
    return None


def require_version(deadline: float, cancelled: Event) -> None:
    """허용된 고정 버전의 공식 CLI인지 확인"""
    code, version, _ = invoke(("--version",), deadline, cancelled)
    if code or re.fullmatch(rb"(?:(?:agy(?: version)?|Antigravity CLI)[ \t]+)?v?" + re.escape(AGY_VERSION.encode()), version.strip()) is None:
        raise AgyError("configuration")


def login_status(deadline: float, cancelled: Event) -> int:
    """고정 CLI 버전을 확인하고 공식 로그인 상태 명령의 종료 코드 반환"""
    require_version(deadline, cancelled)
    code, _, _ = invoke((*SESSION_FLAGS, "login", "--status"), deadline, cancelled)
    return code


def _check_account(*, confirmed: bool, deadline: float, cancelled: Event) -> None:
    """목록 조회와 실행이 공용으로 사용하는 개인 유료 구독·버전·비용 설정 검증"""
    if not confirmed:
        raise AgyError("authentication")
    _check_local_settings()
    if login_status(deadline, cancelled):
        raise AgyError("authentication")


def _listed_models(deadline: float, cancelled: Event) -> dict[str, list[str]]:
    """CLI 카탈로그의 실제 모델 식별자에서 읽기 정책으로 허용한 모델과 강도 추출"""
    code, output, _ = invoke((*SESSION_FLAGS, "models"), deadline, cancelled)
    if code:
        raise AgyError("configuration")
    listed = set(re.findall(rb"[A-Za-z0-9_.-]+", output))
    models: dict[str, list[str]] = {}
    for model in sorted(MODELS):
        efforts = [effort for effort in EFFORTS if f"{model}-{effort}".encode("ascii") in listed]
        if efforts or model.encode("ascii") in listed:
            models[model] = efforts
    return models


def model_catalog(*, confirmed: bool, deadline: float, cancelled: Event) -> dict[str, object]:
    """추론 호출 없이 현재 구독 계정에서 선택 가능한 모델과 강도 반환"""
    try:
        _check_account(confirmed=confirmed, deadline=deadline, cancelled=cancelled)
        return {"models": [
            {"model_id": model_id, "efforts": efforts}
            for model_id, efforts in _listed_models(deadline, cancelled).items()
        ]}
    except AgyError as error:
        if error.code == "cleanup_failed":
            raise
        return {"models": [], "error_code": "connection" if error.code == "cancelled" else error.code}
    except (OSError, ValueError, subprocess.SubprocessError, RecursionError):
        return {"models": [], "error_code": "configuration"}


def readiness(options: ModelOptions, *, confirmed: bool, deadline: float, cancelled: Event) -> dict[str, object]:
    """계정 소유자의 플랜 확인에 더해 CLI 로그인·모델·비용·포함량을 새로 점검"""
    state: dict[str, object] = {"ready": False}
    try:
        login = login_status(deadline, cancelled)
        if login != 0:
            state["account_state"] = "login_required" if login == 1 else "unknown"
            raise AgyError("authentication" if login == 1 else "configuration")
        state.update(account_state="authenticated", auth_mode="google")
        if not confirmed:
            raise AgyError("authentication")
        state["paid_subscription"] = True
        _check_local_settings()
        state["credits_blocked"] = True
        efforts = _listed_models(deadline, cancelled).get(options.model_id)
        if efforts is None or (options.effort is not None and options.effort not in efforts):
            raise AgyError("configuration")
        code, data, _ = invoke((*SESSION_FLAGS, "usage", "--json"), deadline, cancelled)
        if code:
            raise AgyError("configuration")
        available, reset_at = _quota(data)
        state.update(ready=available, included_quota_available=available, checked_at=int(time()))
        if not available:
            state.update(error_code="subscription_limit", quota_reset_at=reset_at)
    except AgyError as error:
        if error.code == "cleanup_failed":
            raise
        if error.code == "authentication":
            state["paid_subscription"] = False
        state["error_code"] = "connection" if error.code == "cancelled" else error.code
    except (OSError, ValueError, subprocess.SubprocessError, RecursionError):
        state["error_code"] = "configuration"
    return state


def _read_result(output: bytes, stderr: bytes, code: int, expected: str) -> None:
    """공급자 원문은 폐기하고 허용된 읽기 및 일치하는 종료 이벤트만 성공 처리"""
    result = None
    initialized = False
    read_done = False
    try:
        for line in output.splitlines():
            if not line.strip():
                continue
            event = json.loads(line)
            if result is not None:
                raise AgyError("invalid_response")
            if event["event"] == "init":
                if initialized or event["init"]["permission_mode"] != "request-review":
                    raise AgyError("permission_denied")
                initialized = True
            if event["event"] == "step_update":
                step = event["step_update"]
                if step.get("subagent_info") or step.get("step_type") == "tool":
                    if step.get("tool_name") != "read_file" or step.get("subagent_info"):
                        raise AgyError("permission_denied")
                    if step.get("state") == "DONE":
                        info = step.get("tool_info", {})
                        if not info.get("output") or info.get("error"):
                            raise AgyError("permission_denied")
                        read_done = True
            if event["event"] == "result":
                result = event["result"]
        error = str(result.get("error", "")) if isinstance(result, dict) else ""
        if code:
            error += "\n" + stderr.decode("utf-8", errors="replace")
        if re.search(r"subscription[_ ]limit|quota[_ ](?:exhausted|exceeded)|usage limit", error, re.I):
            raise AgyError("subscription_limit")
        if re.search(rb"\b(?:denied|requires approval|not approved)\b", stderr, re.I):
            raise AgyError("permission_denied")
        if code:
            raise AgyError("execution_failed")
        if (
            not initialized or not read_done or result["status"] != "SUCCESS"
            or result.get("error") or result.get("structured_output") != {"text": expected}
        ):
            raise AgyError("invalid_response")
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
        raise AgyError("invalid_response") from None


def execute(options: ModelOptions, expected: str, deadline: float, cancelled: Event) -> None:
    """선택 모델·강도로 정해진 샘플 프롬프트만 한 번 실행"""
    arguments = (*SESSION_FLAGS, "--disable-slash-commands", "--model", options.model_id)
    if options.effort is not None:
        arguments += ("--effort", options.effort)
    trailing = ("--output-format", "stream-json", "--json-schema", json.dumps(FIXTURE_SCHEMA), "-p", FIXTURE_PROMPT)
    code, output, stderr = invoke((*arguments, *trailing), deadline, cancelled)
    _read_result(output, stderr, code, expected)
