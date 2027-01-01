"""공식 Antigravity CLI의 브라우저 동의 및 일회용 승인 코드 세션"""

import os
import re
import select
import subprocess
from contextlib import suppress
from errno import EIO
from threading import Event, Lock, Thread
from time import monotonic
from urllib.parse import urlsplit
from uuid import uuid4

from adapters import antigravity as agy


LOGIN_SECONDS = 300
MAX_LOGIN_OUTPUT = 16 * 1024
CODE_PATTERN = re.compile(r"[A-Za-z0-9._~+/-]{1,512}")
URL_PATTERN = re.compile(rb"https://[!-~]+(?=[\s\x1b])")


def official_login_url(output: bytes) -> str | None:
    """제한된 CLI 출력에서 Google 공식 동의 링크만 선택"""
    for match in URL_PATTERN.finditer(output):
        link = match.group().decode("ascii")
        if len(link) > 4096 or "\\" in link or "#" in link:
            continue
        try:
            url = urlsplit(link)
        except ValueError:
            continue
        if (
            (url.scheme, url.netloc, url.fragment) == ("https", "accounts.google.com", "")
            and url.path in ("/o/oauth2/v2/auth", "/o/oauth2/auth") and url.query
        ):
            return link
    return None


def _spawn_login() -> tuple[subprocess.Popen[bytes], int]:
    """CLI의 대화형 공식 입력용 Linux 터미널을 열고 입력 반향 차단"""
    import pty
    import termios

    master, terminal = pty.openpty()
    try:
        attributes = termios.tcgetattr(terminal)
        attributes[3] &= ~termios.ECHO
        termios.tcsetattr(terminal, termios.TCSANOW, attributes)
        os.set_blocking(master, False)
        process = subprocess.Popen(
            (str(agy.AGY_BINARY), *agy.SESSION_FLAGS, "login", "--no-browser"),
            cwd=agy.FIXTURE_FILE.parent, env=agy.cli_environment(),
            stdin=terminal, stdout=terminal, stderr=terminal, start_new_session=True,
        )
        return process, master
    except BaseException:
        os.close(master)
        raise
    finally:
        os.close(terminal)


class LoginSession:
    """하나의 만료 가능한 공식 로그인과 종료 결과만 메모리에 보관"""

    def __init__(self) -> None:
        """요청 ID를 발급하고 버전 확인과 로그인 수명주기를 배경에서 시작"""
        self.id = str(uuid4())
        self.cancelled = Event()
        self.finished = Event()
        self.lock = Lock()
        self.state = "pending"
        self.url: str | None = None
        self.master: int | None = None
        self.submitted = False
        self.cleanup_failed = False
        self.deadline = monotonic() + LOGIN_SECONDS
        Thread(target=self._run, name="antigravity-login", daemon=True).start()

    def status(self, *, include_link: bool) -> dict[str, str]:
        """대기 중인 요청과 허용된 호출의 동의 주소를 반환"""
        with self.lock:
            if not self.finished.is_set():
                pending = {"state": "pending", "login_id": self.id}
                if include_link and self.url and not self.cancelled.is_set() and monotonic() < self.deadline:
                    pending["auth_url"] = self.url
                return pending
            return {"state": self.state}

    def submit(self, code: str) -> bool:
        """활성 공식 프롬프트에 승인 코드를 한 번만 전달"""
        if CODE_PATTERN.fullmatch(code) is None:
            raise ValueError
        with self.lock:
            if (
                self.finished.is_set() or self.cancelled.is_set() or self.master is None
                or self.url is None or self.submitted or monotonic() >= self.deadline
            ):
                return False
            data = code.encode("ascii") + b"\n"
            self.submitted = True
            self.url = None
            try:
                if os.write(self.master, data) != len(data):
                    self.cancelled.set()
                    return False
            except OSError:
                self.cancelled.set()
                return False
            return True

    def _monitor(self, process: subprocess.Popen[bytes], master: int) -> str:
        """취소·만료와 크기 제한을 적용하며 CLI 종료 여부 확인"""
        output = bytearray()
        total_bytes = 0
        while not self.cancelled.is_set() and monotonic() < self.deadline:
            exit_code = process.poll()
            if exit_code is not None:
                return "verifying" if exit_code == 0 else "failed"
            readable, _, _ = select.select([master], [], [], 0.1)
            if not readable:
                continue
            try:
                chunk = os.read(master, 4096)
            except BlockingIOError:
                continue
            except OSError as error:
                # Linux PTY는 자식 종료 직전 EOF 대신 EIO를 반환할 수 있음
                if error.errno != EIO:
                    raise
                self.cancelled.wait(0.05)
                continue
            total_bytes += len(chunk)
            if total_bytes > MAX_LOGIN_OUTPUT:
                return "failed"
            with self.lock:
                if self.submitted or self.url:
                    output.clear()
                    continue
                output.extend(chunk)
                self.url = official_login_url(output)
        return "cancelled" if self.cancelled.is_set() else "expired"

    def _run(self) -> None:
        """전용 인증 홈으로 로그인하고 CLI 종료 및 계정 상태 확인"""
        process = None
        master = None
        result = "failed"
        try:
            agy.require_version(monotonic() + 3, self.cancelled)
            if not self.cancelled.is_set():
                process, master = _spawn_login()
                with self.lock:
                    self.master = master
                result = self._monitor(process, master)
        except agy.AgyError as error:
            self.cleanup_failed = error.code == "cleanup_failed"
        except OSError:
            pass
        finally:
            with self.lock:
                self.master = None
                self.url = None
            if process is not None:
                try:
                    agy.stop_process(process)
                except agy.AgyError:
                    self.cleanup_failed = True
            if master is not None:
                with suppress(OSError):
                    os.close(master)
            if result == "verifying" and not self.cleanup_failed:
                try:
                    if agy.login_status(monotonic() + 3, self.cancelled) == 0:
                        result = "authenticated"
                except agy.AgyError as error:
                    self.cleanup_failed = error.code == "cleanup_failed"
                except OSError:
                    pass
            with self.lock:
                if self.cleanup_failed:
                    self.state = "failed"
                elif self.cancelled.is_set():
                    self.state = "cancelled"
                else:
                    self.state = "failed" if result == "verifying" else result
                self.finished.set()
