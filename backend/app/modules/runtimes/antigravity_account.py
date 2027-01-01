"""Office와 공식 Antigravity CLI 사이의 로그인 요청 및 공개 응답 계약"""

from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import Field, model_validator

from app.modules.runtimes.contracts import ExecutionId, ProfileId, RuntimeContract


class AntigravityLoginRequest(RuntimeContract):
    """등록된 실행기와 같은 공식 로그인 시도에 한정된 관리 요청"""

    runner_id: ProfileId
    action: Literal["status", "start", "submit", "cancel"]
    login_id: ExecutionId | None = None
    code: Annotated[str, Field(pattern=r"^[A-Za-z0-9._~+/-]{1,512}$")] | None = Field(default=None, repr=False)

    @model_validator(mode="after")
    def check_action_fields(self) -> "AntigravityLoginRequest":
        """대기 세션에만 승인 코드를 제출하거나 취소하도록 요청 검증"""
        if (self.action != "start") != (self.login_id is not None) or (
            (self.action == "submit") != (self.code is not None)
        ):
            raise ValueError("로그인 요청과 세션을 확인해 주세요.")
        return self


class AntigravityLoginResponse(RuntimeContract):
    """공식 CLI 원문과 승인 코드를 제외한 상태 및 공급자 동의 링크"""

    state: Literal["pending", "authenticated", "cancelled", "expired", "busy", "failed"]
    login_id: ExecutionId | None = None
    auth_url: Annotated[str, Field(max_length=4096)] | None = None

    @model_validator(mode="after")
    def check_google_url(self) -> "AntigravityLoginResponse":
        """대기 세션에서만 Google 공식 HTTPS 동의 URL 허용"""
        if (self.state == "pending") != (self.login_id is not None):
            raise ValueError("대기 중인 Google 로그인 ID를 확인할 수 없습니다.")
        if self.auth_url is not None:
            url = urlsplit(self.auth_url)
            if (
                self.state != "pending" or (url.scheme, url.netloc, url.fragment) != ("https", "accounts.google.com", "")
                or not self.auth_url.startswith("https://accounts.google.com/")
                or url.path not in ("/o/oauth2/v2/auth", "/o/oauth2/auth") or not url.query
                or any(not 33 <= ord(char) <= 126 or char in "\\#" for char in self.auth_url)
            ):
                raise ValueError("공식 Google 동의 주소를 확인할 수 없습니다.")
        return self
