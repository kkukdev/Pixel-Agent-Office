"""고정 버전 Codex App Server의 공식 ChatGPT 로그인과 전용 인증 홈 관리"""

import json
import re
import subprocess
from pathlib import Path
from queue import Empty, Full, Queue
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic, time
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

from adapters import codex


RPC_SECONDS = 3
LOGIN_SECONDS = 300
PERSONAL_PLANS = {"plus", "pro", "prolite", "promax"}
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,95}")
EFFORT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}")
MAX_MODELS = 100
MAX_MODEL_PAGES = 4


class AppServerError(RuntimeError):
    """선별한 상태 코드만 호출자에게 전달하는 프로토콜 오류"""


class AppServer:
    """단일 호출자가 stdio의 계정 RPC와 로그인 완료 알림을 처리하는 세션"""

    def __init__(self, scratch: Path, deadline: float) -> None:
        """공식 고정 버전을 검사하고 독립 프로세스로 JSONL 연결 초기화"""
        code, version = codex._invoke(("--version",), scratch, deadline, Event())
        if code or version.strip() != f"codex-cli {codex.CODEX_VERSION}".encode("ascii"):
            raise AppServerError("unsupported_version")
        self.messages: Queue[dict | None] = Queue(maxsize=32)
        self.completions: dict[str, bool] = {}
        self.sequence = 0
        self.process = subprocess.Popen(
            (str(codex.CODEX_BINARY), *codex.AUTH_FLAGS, "app-server", "--listen", "stdio://"),
            cwd=scratch, env=codex.codex_environment(scratch), stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True,
        )
        self.reader = Thread(target=self._read, daemon=True)
        self.reader.start()
        try:
            self.call("initialize", {"clientInfo": {"name": "pixel_agent_office", "version": "0.1.0"}}, deadline)
            self._send({"method": "initialized"})
        except (AppServerError, OSError):
            self.close()
            raise

    def _read(self) -> None:
        """로그인 완료 및 RPC 응답만 버퍼링하고 원시 출력과 계정 알림 기록 방지"""
        try:
            while line := self.process.stdout.readline(codex.MAX_OUTPUT_BYTES + 1):
                if len(line) > codex.MAX_OUTPUT_BYTES:
                    break
                message = json.loads(line)
                if not isinstance(message, dict):
                    break
                if "id" in message or message.get("method") == "account/login/completed":
                    self.messages.put_nowait(message)
        except (ValueError, OSError, Full, RecursionError):
            pass
        finally:
            try:
                self.messages.put_nowait(None)
            except Full:
                pass

    def _send(self, message: dict) -> None:
        """허용된 소형 RPC 요청을 한 줄로 전달"""
        self.process.stdin.write(json.dumps(message).encode("utf-8") + b"\n")
        self.process.stdin.flush()

    def _record_completion(self, message: dict) -> None:
        """현재 로그인에 대조할 수 있도록 UUID와 성공 여부만 저장"""
        params = message.get("params")
        if isinstance(params, dict) and isinstance(params.get("loginId"), str):
            if len(self.completions) >= 8:
                self.completions.clear()
            self.completions[params["loginId"]] = params.get("success") is True

    def call(self, method: str, params: dict, deadline: float) -> dict:
        """같은 요청 ID의 결과를 기다리며 먼저 도착한 완료 알림 수집"""
        self.sequence += 1
        self._send({"id": self.sequence, "method": method, "params": params})
        while (remaining := deadline - monotonic()) > 0:
            try:
                message = self.messages.get(timeout=remaining)
            except Empty:
                break
            if message is None:
                break
            if message.get("method") == "account/login/completed":
                self._record_completion(message)
            elif type(message.get("id")) is int and message["id"] == self.sequence:
                if isinstance(message.get("result"), dict) and "error" not in message:
                    return message["result"]
                raise AppServerError("failed")
        raise AppServerError("failed")

    def completion(self, login_id: str) -> bool | None:
        """대기 중인 브라우저 로그인의 완료 알림을 블로킹 없이 조회"""
        while True:
            try:
                message = self.messages.get_nowait()
            except Empty:
                break
            if message is None:
                raise AppServerError("failed")
            if message.get("method") == "account/login/completed":
                self._record_completion(message)
        return self.completions.pop(login_id, None)

    def models(self, deadline: float) -> list[dict[str, object]]:
        """공식 목록에서 노출된 텍스트 모델 ID와 지원 강도만 제한적으로 수집"""
        models: dict[str, list[str]] = {}
        params: dict[str, object] = {"includeHidden": False, "limit": MAX_MODELS}
        seen_cursors: set[str] = set()
        for _ in range(MAX_MODEL_PAGES):
            response = self.call("model/list", params, deadline)
            if not isinstance(response.get("data"), list):
                raise AppServerError("failed")
            for entry in response["data"]:
                model = _parse_model(entry)
                if model is None:
                    continue
                model_id, efforts = model
                if models.setdefault(model_id, efforts) != efforts or len(models) > MAX_MODELS:
                    raise AppServerError("failed")
            cursor = response.get("nextCursor")
            if cursor is None:
                return [{"model_id": name, "efforts": efforts} for name, efforts in models.items()]
            if not isinstance(cursor, str) or not 0 < len(cursor) <= 512 or cursor in seen_cursors:
                raise AppServerError("failed")
            seen_cursors.add(cursor)
            params["cursor"] = cursor
        raise AppServerError("failed")

    def close(self) -> None:
        """콜백 서버를 포함한 프로세스 그룹과 stdio 파이프 정리"""
        try:
            self.process.stdin.close()
        finally:
            try:
                codex._stop_group(self.process)
            finally:
                self.reader.join(timeout=1)
                if not self.reader.is_alive():
                    self.process.stdout.close()
                else:
                    raise AppServerError("unavailable")


def _parse_model(entry: object) -> tuple[str, list[str]] | None:
    """모델 목록 응답에서 숨김·비텍스트 모델을 제외하고 저장 가능한 값 검증"""
    if not isinstance(entry, dict) or type(entry.get("hidden")) is not bool:
        raise AppServerError("failed")
    modalities = entry.get("inputModalities", ["text"])
    if not isinstance(modalities, list):
        raise AppServerError("failed")
    if entry["hidden"] or "text" not in modalities:
        return None
    model_id = entry.get("model")
    options = entry.get("supportedReasoningEfforts")
    if not isinstance(model_id, str) or not MODEL_ID.fullmatch(model_id) or not isinstance(options, list) or len(options) > 16:
        raise AppServerError("failed")
    efforts: dict[str, None] = {}
    for option in options:
        effort = option.get("reasoningEffort") if isinstance(option, dict) else None
        if not isinstance(effort, str) or not EFFORT.fullmatch(effort):
            raise AppServerError("failed")
        efforts[effort] = None
    return model_id, list(efforts)


def _included_quota(response: dict, now: int) -> tuple[bool | None, int | None]:
    """공식 Codex 기본 버킷만 읽고 크레딧과 다른 모델 버킷은 포함량에서 제외"""
    buckets = response.get("rateLimitsByLimitId")
    if buckets is not None:
        if not isinstance(buckets, dict):
            return None, None
        bucket = buckets.get("codex")
    else:
        bucket = response.get("rateLimits")
    if not isinstance(bucket, dict) or bucket.get("limitId") != "codex":
        return None, None
    reason = bucket.get("rateLimitReachedType")
    if reason not in (None, "rate_limit_reached"):
        return None, None

    windows = []
    for key in ("primary", "secondary"):
        window = bucket.get(key)
        if not isinstance(window, dict):
            continue
        used = window.get("usedPercent")
        reset = window.get("resetsAt")
        if type(used) not in (int, float) or not 0 <= used <= 100:
            continue
        reset_at = reset if type(reset) is int and now < reset <= 253402300799 else None
        windows.append((used, reset_at))
    exhausted = [reset for used, reset in windows if used == 100]
    if exhausted or reason == "rate_limit_reached":
        reset_at = max(exhausted) if exhausted and all(reset is not None for reset in exhausted) else None
        return False, reset_at
    if len(windows) == 2 and all(reset is not None for _, reset in windows):
        return True, None
    return None, None


class CodexAccount:
    """단일 관리자 설치의 공식 브라우저 로그인 하나와 종료 상태 관리"""

    def __init__(self, scratch: Path) -> None:
        """인증 파일을 읽지 않고 전용 App Server로 계정 상태 확인 준비"""
        self.scratch = scratch
        self.session: AppServer | None = None
        self.pending: tuple[str, str, float] | None = None
        self.outcome: str | None = None
        self.disabled = False

    def close(self) -> None:
        """다음 조작 전에 이전 콜백 리스너와 프로세스 종료 확인"""
        if self.session is not None:
            try:
                self.session.close()
            except (OSError, AppServerError, codex.CodexRunError):
                self.disabled = True
                raise AppServerError("unavailable") from None
            finally:
                self.session = None
                self.pending = None

    def _session(self, deadline: float) -> AppServer:
        """전용 홈에서만 App Server를 시작하고 실패한 정리 뒤 재기동 차단"""
        if self.disabled:
            raise AppServerError("unavailable")
        if self.session is None:
            self.session = AppServer(self.scratch, deadline)
        return self.session

    def settle(self, deadline: float) -> None:
        """완료·거절·만료를 확인하고 만료된 공식 콜백을 회수"""
        if self.pending is None:
            return
        login_id, _, expires = self.pending
        session = self._session(deadline)
        completed = session.completion(login_id)
        if completed is not None:
            self.pending = None
            self.outcome = None if completed else "denied"
        elif monotonic() >= expires:
            self._cancel(login_id, deadline, "expired")

    def _cancel(self, login_id: str, deadline: float, reason: str) -> bool:
        """공식 취소 요청 이후 리스너를 닫고 이미 종료된 동의와 취소 성공 구분"""
        try:
            result = self._session(deadline).call("account/login/cancel", {"loginId": login_id}, deadline)
            if result.get("status") not in ("canceled", "notFound"):
                raise AppServerError("failed")
            # 콜백이 이미 끝난 경우 저장된 계정이 있는지 상태 조회에서 대조
            self.outcome = reason
            return result["status"] == "canceled"
        finally:
            self.close()

    def request(self, action: str, login_id: str | None = None) -> dict[str, str]:
        """공식 동의 링크와 정규화 상태만 반환하고 토큰과 이메일은 폐기"""
        deadline = monotonic() + RPC_SECONDS
        try:
            return self._request(action, login_id, deadline)
        except (AppServerError, OSError, ValueError, codex.CodexRunError) as error:
            return {"state": self._recover(error)}

    def models(self) -> dict[str, object]:
        """ChatGPT 로그인 완료를 확인한 같은 세션에서 목록 RPC만 호출"""
        deadline = monotonic() + RPC_SECONDS
        try:
            self.settle(deadline)
            if self.pending:
                return {"models": [], "error_code": "authentication"}
            session = self._session(deadline)
            account = session.call("account/read", {"refreshToken": False}, deadline).get("account")
            if not isinstance(account, dict) or account.get("type") != "chatgpt":
                return {"models": [], "error_code": "authentication"}
            return {"models": session.models(deadline)}
        except (AppServerError, OSError, ValueError, codex.CodexRunError) as error:
            state = self._recover(error)
            code = "configuration" if state in ("unsupported_version", "unavailable") else "upstream"
            return {"models": [], "error_code": code}

    def readiness(self) -> dict[str, object]:
        """개인 구독의 공식 기본 포함량만 조회하고 비용 차단 미확인 상태 유지"""
        state: dict[str, object] = {"ready": False}
        deadline = monotonic() + RPC_SECONDS
        try:
            account_state = self._request("status", None, deadline)["state"]
        except (AppServerError, OSError, ValueError, codex.CodexRunError) as error:
            self._recover(error)
            return {**state, "account_state": "unknown", "error_code": "configuration"}
        if account_state not in ("authenticated", "plan_unconfirmed"):
            visible = account_state if account_state in ("login_required", "pending", "expired") else "unknown"
            return {**state, "account_state": visible, "error_code": "authentication"}
        state.update(account_state="authenticated", auth_mode="chatgpt", paid_subscription=account_state == "authenticated")
        if account_state != "authenticated":
            return {**state, "error_code": "authentication"}

        # 공식 한도 응답은 자동 충전 차단을 증명하지 않으므로 모델 실행과 독립 표시
        state["error_code"] = "credits_not_blocked"
        try:
            response = self._session(deadline).call("account/rateLimits/read", {}, deadline)
            checked_at = int(time())
            available, reset_at = _included_quota(response, checked_at)
            if available is not None:
                state.update(included_quota_available=available, checked_at=checked_at, quota_reset_at=reset_at)
        except (AppServerError, OSError, ValueError, codex.CodexRunError) as error:
            self._recover(error)
        return state

    def _recover(self, error: Exception) -> str:
        """RPC 실패 뒤 자식 연결을 정리하고 원문 없는 상태 반환"""
        state = str(error) if isinstance(error, AppServerError) else "failed"
        if state == "unavailable" or (
            isinstance(error, codex.CodexRunError) and error.result.reason == "cleanup_failed"
        ):
            self.disabled = True
            state = "unavailable"
        try:
            self.close()
        except AppServerError:
            state = "unavailable"
        self.outcome = state
        return state

    def _request(self, action: str, login_id: str | None, deadline: float) -> dict[str, str]:
        """대기 중인 로그인과 계정 연결 상태에 따라 고정 계정 RPC 분배"""
        self.settle(deadline)
        if self.pending:
            current, url, _ = self.pending
            if action == "start":
                return {"state": "pending", "login_id": current, "auth_url": url}
            if action == "cancel" and login_id == current:
                if self._cancel(current, deadline, "cancelled"):
                    return {"state": "cancelled"}
            elif action == "logout":
                self._cancel(current, deadline, "cancelled")
            else:
                return {"state": "pending", "login_id": current}
        session = self._session(deadline)
        if action == "logout":
            session.call("account/logout", {}, deadline)
            self.close()
            self.outcome = None
            return {"state": "login_required"}
        if action == "start":
            return self._start(session, deadline)
        account = self._session(deadline).call("account/read", {"refreshToken": False}, deadline).get("account")
        if isinstance(account, dict) and account.get("type") == "chatgpt":
            plan = account.get("planType")
            return {"state": "authenticated" if isinstance(plan, str) and plan in PERSONAL_PLANS else "plan_unconfirmed"}
        return {"state": self.outcome or "login_required"}

    def _start(self, session: AppServer, deadline: float) -> dict[str, str]:
        """공식 서버가 생성한 단일 승인 URL과 루프백 콜백만 허용"""
        result = session.call("account/login/start", {"type": "chatgpt", "useHostedLoginSuccessPage": True}, deadline)
        login_id, url = result.get("loginId"), result.get("authUrl")
        if result.get("type") != "chatgpt" or not isinstance(login_id, str) or str(UUID(login_id)) != login_id:
            raise AppServerError("failed")
        if not isinstance(url, str) or len(url) > 4096:
            raise AppServerError("failed")
        parsed = urlsplit(url)
        callbacks = parse_qs(parsed.query).get("redirect_uri", [])
        if (
            (parsed.scheme, parsed.netloc, parsed.path, parsed.fragment)
            != ("https", "auth.openai.com", "/oauth/authorize", "")
            or callbacks not in ([f"http://{host}:{port}/auth/callback"]
                                 for host in ("127.0.0.1", "localhost") for port in (1455, 1457))
        ):
            raise AppServerError("failed")
        self.outcome = None
        self.pending = (login_id, url, monotonic() + LOGIN_SECONDS)
        return {"state": "pending", "login_id": login_id, "auth_url": url}

    def tick(self) -> None:
        """브라우저가 닫혀도 대기 중인 로그인의 만료 및 실패 처리"""
        try:
            self.settle(monotonic() + RPC_SECONDS)
        except (AppServerError, OSError):
            self.outcome = "failed"
            try:
                self.close()
            except AppServerError:
                self.outcome = "unavailable"
