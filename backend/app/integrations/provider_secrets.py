import os
from codecs import BOM_UTF8
from threading import Lock

from dotenv import dotenv_values, set_key

from app.integrations.llm import LLMProviderError
from app.paths import PROJECT_ROOT


PROVIDER_SECRETS_PATH = PROJECT_ROOT / "secrets" / "providers.env"
_write_lock = Lock()


def read_provider_key(env_name: str) -> str:
    """현재 파일 값을 읽고, 항목이 없을 때만 기존 환경변수를 사용한다."""
    try:
        with PROVIDER_SECRETS_PATH.open(encoding="utf-8-sig") as stream:
            values = dotenv_values(stream=stream, interpolate=False)
    except FileNotFoundError:
        values = {}
    except (OSError, UnicodeError):
        raise LLMProviderError("configuration", "공급자 API 키 설정 파일을 읽을 수 없습니다.") from None

    return (values.get(env_name, os.getenv(env_name)) or "").strip()


def save_provider_key(env_name: str, api_key: str) -> None:
    """다른 항목과 주석을 보존하고 갱신한 파일을 한 번에 교체한다."""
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
            # 삭제한 키는 빈 항목으로 남겨 시작할 때 읽어둔 환경변수가 다시 적용되지 않게 한다.
            set_key(PROVIDER_SECRETS_PATH, env_name, api_key, encoding=encoding)
        except (OSError, UnicodeError):
            raise LLMProviderError("configuration", "공급자 API 키 설정 파일에 저장할 수 없습니다.") from None
