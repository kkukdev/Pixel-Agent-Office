"""Cloudflare Access 인증 환경변수 로드 및 도메인 형식 검증 모듈"""

import os
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class AccessSettings:
    """검증된 Cloudflare Access 발급자·대상자·관리자 이메일 설정 모델"""

    issuer: str
    audience: str
    admin_email: str


def _required_env(name: str) -> str:
    """필수 환경변수 값 조회 및 미설정 시 예외 발생

    Args:
        name: 조회할 환경변수 이름

    Returns:
        앞뒤 공백이 제거된 환경변수 문자열

    Raises:
        RuntimeError: 환경변수가 비어 있거나 설정되지 않은 경우 발생
    """
    value = os.getenv(name, "").strip()

    if not value:
        raise RuntimeError(f"환경 변수 {name}이(가) 설정되지 않았습니다.")

    return value


def load_access_settings() -> AccessSettings:
    """환경변수에서 Cloudflare Access 팀 도메인·AUD·관리자 이메일 로드

    Returns:
        정규화·검증된 `AccessSettings` 객체

    Raises:
        RuntimeError: 필수 환경변수 누락 또는 팀 도메인 형식 불일치 시 발생
    """
    team_domain = _required_env("CF_ACCESS_TEAM_DOMAIN").lower()

    # 서명 검증용 발급자는 서버에 등록된 Cloudflare Access 팀 도메인으로 제한
    if not re.fullmatch(
        r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.cloudflareaccess\.com",
        team_domain,
    ):
        raise RuntimeError(
            "CF_ACCESS_TEAM_DOMAIN은 팀이름.cloudflareaccess.com 형식이어야 합니다."
        )

    return AccessSettings(
        issuer=f"https://{team_domain}",
        audience=_required_env("CF_ACCESS_AUDIENCE"),
        admin_email=_required_env("CF_ACCESS_ADMIN_EMAIL").casefold(),
    )
