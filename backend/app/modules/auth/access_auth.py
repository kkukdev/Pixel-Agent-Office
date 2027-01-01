"""Cloudflare Access JWT 검증 및 관리자 이메일 인가 모듈"""

from functools import lru_cache

import jwt
from fastapi import HTTPException, Request
from jwt import PyJWKClient
from jwt.exceptions import (
    InvalidTokenError,
    PyJWKClientConnectionError,
    PyJWKClientError,
    PyJWKSetError,
)

from app.modules.auth.access_settings import AccessSettings, load_access_settings


@lru_cache(maxsize=1)
def _jwks_client(issuer: str) -> PyJWKClient:
    """신뢰하는 Cloudflare 팀 발급자의 공개키 조회 클라이언트 캐시 반환

    Args:
        issuer: Cloudflare Access 팀 발급자 URL

    Returns:
        공개키 캐시를 유지하는 `PyJWKClient` 인스턴스
    """
    return PyJWKClient(
        f"{issuer}/cdn-cgi/access/certs",
        lifespan=300,
        timeout=5,
    )


def require_admin(request: Request) -> None:
    """오피스 Access 애플리케이션의 관리자 인증"""
    verify_access_admin(request)


def verify_access_admin(request: Request, settings: AccessSettings | None = None) -> None:
    """Cloudflare Access JWT 서명·클레임·관리자 이메일 검증

    Args:
        request: `Cf-Access-Jwt-Assertion` 헤더를 포함한 요청 객체
        settings: 별도 Access 앱 설정. 생략 시 오피스 설정 사용

    Raises:
        HTTPException: 토큰 누락·유효하지 않은 토큰(`401`), 관리자 불일치(`403`),
            설정 또는 공개키 조회 오류(`503`)
    """
    tokens = request.headers.getlist("Cf-Access-Jwt-Assertion")
    if len(tokens) != 1 or not tokens[0].strip():
        raise HTTPException(status_code=401, detail="Access 토큰이 필요합니다.")

    if settings is None:
        try:
            settings = load_access_settings()
        except RuntimeError:
            raise HTTPException(status_code=503, detail="Access 인증 설정을 확인해 주세요.") from None

    token = tokens[0].strip()
    try:
        # 헤더의 kid는 공개키 선택에만 사용하고 JWKS 주소는 서버 설정 기준 고정
        header = jwt.get_unverified_header(token)
        key_id = header.get("kid")

        if header.get("alg") != "RS256" or not isinstance(key_id, str) or not key_id:
            raise InvalidTokenError("토큰의 서명 알고리즘 또는 키 ID가 올바르지 않습니다.")

        signing_key = _jwks_client(settings.issuer).get_signing_key(key_id)
        claims = jwt.decode(
            token,
            signing_key,
            algorithms=["RS256"],
            issuer=settings.issuer,
            audience=settings.audience,
            options={"require": ["iss", "aud", "exp", "iat", "nbf", "type", "email"]},
        )

        email = claims["email"]
        if claims["type"] != "app" or not isinstance(email, str) or not email:
            raise InvalidTokenError("토큰에 유효한 사용자 정보가 없습니다.")
    except (PyJWKClientConnectionError, PyJWKSetError):
        raise HTTPException(status_code=503, detail="Access 공개키를 확인할 수 없습니다.") from None
    except (PyJWKClientError, InvalidTokenError):
        raise HTTPException(status_code=401, detail="유효하지 않은 Access 토큰입니다.") from None

    # 서명·만료·발급자 검증 완료 후 관리자 이메일 대소문자 무시 대조
    if email.casefold() != settings.admin_email:
        raise HTTPException(status_code=403, detail="관리자만 접근할 수 있습니다.")
