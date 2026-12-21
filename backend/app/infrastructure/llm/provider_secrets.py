"""공급자 API 키 파일(`secrets/providers.env`) 읽기 및 안전한 저장 모듈"""

import os
from codecs import BOM_UTF8
from threading import Lock

from dotenv import dotenv_values, set_key

from app.infrastructure.llm.llm import LLMProviderError
from app.core.paths import PROJECT_ROOT


PROVIDER_SECRETS_PATH = PROJECT_ROOT / "secrets" / "providers.env"
_write_lock = Lock()


def read_provider_key(env_name: str) -> str:
    """시크릿 파일 값 우선 조회 및 미정의 항목에 한한 환경변수 폴백 반환

    Args:
        env_name: 조회할 공급자 API 키 환경변수 이름

    Returns:
        양끝 공백이 제거된 API 키 문자열(미설정 시 빈 문자열)

    Raises:
        LLMProviderError: 시크릿 파일 읽기 또는 인코딩 오류 시 발생
    """
    try:
        with PROVIDER_SECRETS_PATH.open(encoding="utf-8-sig") as stream:
            values = dotenv_values(stream=stream, interpolate=False)
    except FileNotFoundError:
        values = {}
    except (OSError, UnicodeError):
        raise LLMProviderError("configuration", "공급자 API 키 설정 파일을 읽을 수 없습니다.") from None

    return (values.get(env_name, os.getenv(env_name)) or "").strip()


def save_provider_key(env_name: str, api_key: str) -> None:
    """기존 항목과 주석을 보존하며 공급자 API 키를 시크릿 파일에 갱신 저장

    Args:
        env_name: 저장할 공급자 API 키 환경변수 이름
        api_key: 저장할 키 값(삭제 시 빈 문자열 전달)

    Raises:
        LLMProviderError: 파일 쓰기 또는 인코딩 오류 시 발생
    """
    with _write_lock:
        try:
            PROVIDER_SECRETS_PATH.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            encoding = "utf-8"
            try:
                with PROVIDER_SECRETS_PATH.open("rb") as stream:
                    if stream.read(len(BOM_UTF8)) == BOM_UTF8:
                        encoding = "utf-8-sig"
            except FileNotFoundError:
                pass
            # 삭제한 키는 빈 항목으로 남겨 기동 시 환경변수 재적용 방지
            set_key(PROVIDER_SECRETS_PATH, env_name, api_key, encoding=encoding)
        except (OSError, UnicodeError):
            raise LLMProviderError("configuration", "공급자 API 키 설정 파일에 저장할 수 없습니다.") from None
