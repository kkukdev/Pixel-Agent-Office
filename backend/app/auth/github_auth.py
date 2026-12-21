"""GitHub OAuth PKCE 로그인·콜백·세션 쿠키 검증 및 로그아웃 라우터 모듈"""

import logging
import os
from base64 import urlsafe_b64encode
from dataclasses import dataclass, field
from hashlib import sha256
from secrets import compare_digest, token_urlsafe
from time import monotonic
from urllib.parse import urlencode

import httpx2
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

from app.core.operational_log import log_event


github_auth_router = APIRouter(prefix="/api/auth/github")

CALLBACK_PATH = "/api/auth/github/callback"
OAUTH_STATE_COOKIE = "github_oauth_state"
OAUTH_VERIFIER_COOKIE = "github_oauth_verifier"
SESSION_COOKIE = "office_github_session"
SESSION_MAX_AGE = 3600
GITHUB_API_VERSION = "2026-03-10"


@dataclass(frozen=True)
class GitHubSession:
    """서버 메모리에 보관하는 단일 관리자 GitHub 세션 모델"""

    session_id: str = field(repr=False)
    access_token: str = field(repr=False)
    login: str
    expires_at: float


def _is_local_auth() -> bool:
    """로컬 개발용 콜백 주소 및 비HTTPS 쿠키 옵션 사용 여부 확인

    Returns:
        `GITHUB_AUTH_LOCAL_DEV == "1"` 여부
    """
    return os.getenv("GITHUB_AUTH_LOCAL_DEV") == "1"


def _cookie_security_kwargs(local_dev: bool) -> dict[str, object]:
    """실행 환경에 맞는 공통 쿠키 보안 옵션 반환

    Args:
        local_dev: 로컬 개발 모드 여부

    Returns:
        `httponly`, `secure`, `samesite` 옵션 딕셔너리
    """
    return {"httponly": True, "secure": not local_dev, "samesite": "lax"}


def _load_oauth_config(local_dev: bool) -> tuple[str, str]:
    """OAuth 시작·콜백 교환에 사용할 Client ID와 콜백 URL 검증 및 반환

    Args:
        local_dev: 로컬 개발 모드 여부

    Returns:
        `(client_id, redirect_uri)` 튜플

    Raises:
        HTTPException: 설정 누락 또는 환경별 콜백 스킴·주소 불일치 시 `503`
    """
    client_id = os.getenv("GITHUB_APP_CLIENT_ID", "").strip()
    redirect_uri = os.getenv("GITHUB_AUTH_REDIRECT_URI", "").strip()

    if not client_id or not redirect_uri:
        raise HTTPException(status_code=503, detail="GitHub 로그인 설정을 확인해 주세요.")

    if local_dev:
        if redirect_uri != f"http://localhost:5173{CALLBACK_PATH}":
            raise HTTPException(status_code=503, detail="로컬 GitHub 콜백 주소를 확인해 주세요.")
    elif not redirect_uri.startswith("https://"):
        raise HTTPException(status_code=503, detail="배포 GitHub 콜백에는 HTTPS가 필요합니다.")

    return client_id, redirect_uri


def _exchange_code_and_fetch_user(
    *,
    client_id: str,
    client_secret: str,
    code: str,
    redirect_uri: str,
    verifier: str,
) -> tuple[str, object]:
    """OAuth 인가 코드를 액세스 토큰으로 교환하고 연결된 GitHub 사용자 정보 조회

    Args:
        client_id: GitHub App OAuth Client ID
        client_secret: GitHub App OAuth Client Secret
        code: GitHub 콜백 인가 코드
        redirect_uri: 등록된 콜백 URL
        verifier: PKCE code_verifier 원문

    Returns:
        `(access_token, user_payload)` 튜플

    Raises:
        HTTPException: 토큰 누락(`400`), GitHub 통신·JSON 파싱 실패(`502`)
    """
    stage = "token_exchange"
    try:
        with httpx2.Client(timeout=10) as client:
            token_response = client.post(
                "https://github.com/login/oauth/access_token",
                headers={"Accept": "application/json"},
                data={
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "code": code,
                    "redirect_uri": redirect_uri,
                    "code_verifier": verifier,
                },
            )
            token_response.raise_for_status()
            token_data = token_response.json()
            access_token = (
                token_data.get("access_token") if isinstance(token_data, dict) else None
            )
            if not isinstance(access_token, str) or not access_token:
                raise HTTPException(status_code=400, detail="GitHub 로그인을 다시 시작해 주세요.")

            stage = "user_lookup"
            user_response = client.get(
                "https://api.github.com/user",
                headers={
                    "Accept": "application/vnd.github+json",
                    "Authorization": f"Bearer {access_token}",
                    "X-GitHub-Api-Version": GITHUB_API_VERSION,
                },
            )
            user_response.raise_for_status()
            return access_token, user_response.json()
    except (httpx2.HTTPError, ValueError) as exc:
        status = exc.response.status_code if isinstance(exc, httpx2.HTTPStatusError) else None
        log_event(
            "auth_oauth_failed",
            service="github",
            operation=stage,
            error_type=type(exc).__name__,
            http_status=status,
        )
        logging.getLogger("uvicorn.error").warning(
            "GitHub 인증 실패 stage=%s error=%s status=%s",
            stage,
            type(exc).__name__,
            status,
        )
        raise HTTPException(
            status_code=502,
            detail="GitHub 인증 응답을 확인할 수 없습니다.",
        ) from None


@github_auth_router.get("/login", summary="GitHub 로그인 시작")
def start_github_login() -> RedirectResponse:
    """PKCE 검증용 상태·검증자 쿠키 설정 후 GitHub OAuth 인가 화면으로 리다이렉트

    Returns:
        GitHub OAuth authorize URL로 이동하는 `302 RedirectResponse`
    """
    local_dev = _is_local_auth()
    client_id, redirect_uri = _load_oauth_config(local_dev)

    state = token_urlsafe(32)
    verifier = token_urlsafe(32)
    challenge = urlsafe_b64encode(sha256(verifier.encode("ascii")).digest())

    query = urlencode({
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "state": state,
        "code_challenge": challenge.decode("ascii").rstrip("="),
        "code_challenge_method": "S256",
    })

    response = RedirectResponse(
        f"https://github.com/login/oauth/authorize?{query}",
        status_code=302,
        headers={"Cache-Control": "no-store"},
    )

    cookie_options = _cookie_security_kwargs(local_dev)
    for name, value in (
        (OAUTH_STATE_COOKIE, state),
        (OAUTH_VERIFIER_COOKIE, verifier),
    ):
        response.set_cookie(
            name,
            value,
            max_age=600,
            path=CALLBACK_PATH,
            **cookie_options,  # type: ignore[arg-type]
        )

    log_event("auth_login_started", service="github", operation="oauth_authorize")
    return response


@github_auth_router.get("/callback", summary="GitHub 로그인 콜백")
def github_callback(
    request: Request,
    code: str = "",
    state: str = "",
) -> RedirectResponse:
    """OAuth 콜백 상태·관리자 계정 ID 검증 후 세션 쿠키 발급

    Args:
        request: OAuth 임시 쿠키와 앱 상태를 참조할 요청 객체
        code: GitHub에서 전달한 인가 코드
        state: CSRF 검증용 상태 문자열

    Returns:
        메인 페이지(`/`)로 이동하는 `303 RedirectResponse`

    Raises:
        HTTPException: 파라미터·상태 불일치(`400`), 관리자 계정 불일치(`403`),
            외부 응답 형식 오류(`502`), 인증 환경변수 누락(`503`)
    """
    local_dev = _is_local_auth()
    client_id, redirect_uri = _load_oauth_config(local_dev)

    expected_state = request.cookies.get(OAUTH_STATE_COOKIE, "")
    verifier = request.cookies.get(OAUTH_VERIFIER_COOKIE, "")
    if not code or not verifier or not state or not expected_state:
        log_event(
            "auth_login_rejected",
            service="github",
            operation="oauth_callback",
            error_code="missing_oauth_params",
            http_status=400,
        )
        raise HTTPException(status_code=400, detail="GitHub 로그인을 다시 시작해 주세요.")

    if not compare_digest(state.encode(), expected_state.encode()):
        log_event(
            "auth_login_rejected",
            service="github",
            operation="oauth_callback",
            error_code="invalid_oauth_state",
            http_status=400,
        )
        raise HTTPException(status_code=400, detail="GitHub 로그인 요청을 확인할 수 없습니다.")

    client_secret = os.getenv("GITHUB_APP_CLIENT_SECRET", "").strip()
    admin_id = os.getenv("GITHUB_AUTH_ADMIN_USER_ID", "").strip()
    if not client_secret or not admin_id.isascii() or not admin_id.isdecimal():
        raise HTTPException(status_code=503, detail="GitHub 관리자 인증 설정을 확인해 주세요.")

    access_token, user = _exchange_code_and_fetch_user(
        client_id=client_id,
        client_secret=client_secret,
        code=code,
        redirect_uri=redirect_uri,
        verifier=verifier,
    )

    if not isinstance(user, dict) or type(user.get("id")) is not int:
        raise HTTPException(status_code=502, detail="GitHub 사용자 ID를 확인할 수 없습니다.")

    if str(user["id"]) != admin_id:
        log_event(
            "auth_login_rejected",
            service="github",
            operation="oauth_callback",
            error_code="unauthorized_user",
            http_status=403,
        )
        raise HTTPException(status_code=403, detail="등록된 GitHub 관리자 계정으로 로그인해 주세요.")

    login = user.get("login")
    if not isinstance(login, str) or not login:
        raise HTTPException(status_code=502, detail="GitHub 사용자명을 확인할 수 없습니다.")

    session = GitHubSession(
        session_id=token_urlsafe(32),
        access_token=access_token,
        login=login,
        expires_at=monotonic() + SESSION_MAX_AGE,
    )
    request.app.state.github_session = session

    response = RedirectResponse(
        "/",
        status_code=303,
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )
    response.set_cookie(
        SESSION_COOKIE,
        session.session_id,
        max_age=SESSION_MAX_AGE,
        **_cookie_security_kwargs(local_dev),  # type: ignore[arg-type]
    )
    for name in (OAUTH_STATE_COOKIE, OAUTH_VERIFIER_COOKIE):
        response.delete_cookie(name, path=CALLBACK_PATH)

    log_event("auth_login_succeeded", service="github", operation="oauth_callback", status="signed_in")
    return response


def _find_github_session(request: Request) -> GitHubSession | None:
    """요청 쿠키와 서버 메모리 세션의 일치 여부 및 만료 시각 확인

    Args:
        request: 세션 쿠키와 앱 상태를 보유한 요청 객체

    Returns:
        유효한 `GitHubSession` 또는 `None`
    """
    session = getattr(request.app.state, "github_session", None)
    session_id = request.cookies.get(SESSION_COOKIE, "")

    if session is None or not compare_digest(session_id.encode(), session.session_id.encode()):
        return None

    if session.expires_at <= monotonic():
        log_event(
            "auth_session_expired",
            service="github",
            operation="session_check",
            error_code="session_expired",
            http_status=401,
        )
        return None

    return session


def require_github_session(request: Request) -> GitHubSession:
    """유효한 관리자 GitHub 세션 필수 검증 의존성

    Args:
        request: 현재 HTTP 요청 객체

    Returns:
        인증된 `GitHubSession` 객체

    Raises:
        HTTPException: 세션이 없거나 만료된 경우 `401`
    """
    session = _find_github_session(request)

    if session is None:
        raise HTTPException(status_code=401, detail="GitHub 로그인이 필요합니다.")

    return session


@github_auth_router.get("/session", summary="연결된 GitHub 계정 조회")
def read_github_session(request: Request) -> JSONResponse:
    """현재 세션 쿠키 검증 후 연결된 GitHub 로그인명 반환

    Args:
        request: 세션 쿠키를 포함한 요청 객체

    Returns:
        `{"login": ...}` JSON 응답(`Cache-Control: no-store`)
    """
    session = require_github_session(request)

    return JSONResponse({"login": session.login}, headers={"Cache-Control": "no-store"})


@github_auth_router.post("/logout", status_code=204, summary="GitHub 로그아웃")
def logout_github(request: Request) -> Response:
    """서버 세션 제거 및 브라우저 세션 쿠키 삭제 처리

    Args:
        request: CSRF 헤더와 세션 쿠키를 포함한 요청 객체

    Returns:
        로그아웃 완료 시 `204 No Content`

    Raises:
        HTTPException: `X-Office-Action: github-logout` 헤더 불일치 시 `403`
    """
    local_dev = _is_local_auth()

    # 외부 사이트 단순 폼 제출을 통한 강제 로그아웃 차단
    if request.headers.get("X-Office-Action") != "github-logout":
        raise HTTPException(status_code=403, detail="로그아웃 요청을 확인할 수 없습니다.")

    if _find_github_session(request) is not None:
        request.app.state.github_session = None

    log_event("auth_logout_succeeded", service="github", operation="logout", status="signed_out")
    response = Response(status_code=204, headers={"Cache-Control": "no-store"})
    response.delete_cookie(
        SESSION_COOKIE,
        path="/",
        **_cookie_security_kwargs(local_dev),  # type: ignore[arg-type]
    )

    return response
