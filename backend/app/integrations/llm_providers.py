from contextlib import nullcontext

from app.integrations.exaone import K_EXAONE_MODEL_ID, ExaoneProvider
from app.integrations.gemini import GeminiProvider
from app.integrations.llm import ChatMessage, LLMProvider, LLMProviderError
from app.integrations.nvidia import NvidiaProvider
from app.integrations.openai_api import OpenAIProvider
from app.integrations.provider_secrets import read_provider_key
from app.operational_log import trace_external_request


DEFAULT_PROVIDER_ID = "nvidia"
DEFAULT_LLM_TIMEOUT_SECONDS = 300.0
PROBE_LLM_TIMEOUT_SECONDS = 120.0
PROVIDER_LLM_TIMEOUT_SECONDS: dict[str, float] = {
    "exaone": 3600.0,
}
# EXAONE은 추론과 최종 답변에 같은 생성 토큰 한도를 사용한다.
PROVIDER_DEFAULT_MAX_TOKENS: dict[str, int] = {
    "exaone": 8192,
}

LLM_PROVIDERS: dict[str, LLMProvider] = {
    DEFAULT_PROVIDER_ID: NvidiaProvider(),
    "openai": OpenAIProvider(),
    "gemini": GeminiProvider(),
    "exaone": ExaoneProvider(),
}


def provider_has_key(provider_id: str) -> bool:
    return bool(read_provider_key(LLM_PROVIDERS[provider_id].api_key_env))


def require_provider_key(provider_id: str) -> str:
    key_env = LLM_PROVIDERS[provider_id].api_key_env
    key = read_provider_key(key_env)
    if not key:
        raise LLMProviderError("configuration", f"{key_env}를 설정해 주세요.")
    return key


def list_provider_models(provider_id: str) -> list[str]:
    return LLM_PROVIDERS[provider_id].list_models(api_key=require_provider_key(provider_id))


def resolve_llm_timeout_seconds(
    provider_id: str,
    default: float = DEFAULT_LLM_TIMEOUT_SECONDS,
) -> float:
    """공급자 특성에 맞는 기본 텍스트 생성 제한 시간(초)을 반환한다."""
    return PROVIDER_LLM_TIMEOUT_SECONDS.get(provider_id, default)


def resolve_model_max_tokens(
    provider_id: str,
    configured_max_tokens: int | None,
    *,
    default: int,
) -> int:
    """역할 모델에 지정된 max_tokens를 우선 적용하고, 미설정 시 공급자·작업 기본값을 반환한다."""
    if configured_max_tokens is not None:
        return configured_max_tokens
    return PROVIDER_DEFAULT_MAX_TOKENS.get(provider_id, default)


def validate_provider_key(provider_id: str, api_key: str) -> None:
    """저장하기 전에 새 키로 해당 공급자에 인증한다."""
    provider = LLM_PROVIDERS[provider_id]
    if provider_id == "exaone":
        # EXAONE 모델 목록은 고정 값이라 실제 텍스트 요청으로 인증을 확인한다.
        try:
            provider.complete_text(
                K_EXAONE_MODEL_ID, [{"role": "user", "content": "Reply briefly with OK."}],
                api_key=api_key, max_tokens=provider.probe_max_tokens,
                timeout_seconds=PROBE_LLM_TIMEOUT_SECONDS,
                options=provider.completion_options(K_EXAONE_MODEL_ID, direct=True),
            )
        except LLMProviderError as error:
            # 공급자가 요청을 받아 생성을 시작했다면 키의 유효성은 확인됐다.
            if error.code != "incomplete_response":
                raise
    else:
        provider.list_models(api_key=api_key)


def complete_model_text(
    provider_id: str,
    model_id: str,
    messages: list[ChatMessage],
    *,
    max_tokens: int,
    timeout_seconds: float | None = None,
    direct: bool = False,
    task_id: str | None = None,
) -> str:
    provider = LLM_PROVIDERS[provider_id]
    api_key = require_provider_key(provider_id)
    effective_timeout = (
        resolve_llm_timeout_seconds(provider_id)
        if timeout_seconds is None
        else timeout_seconds
    )
    with trace_external_request(task_id, provider_id, "generate_text") if task_id is not None else nullcontext():
        return provider.complete_text(
            model_id, messages, api_key=api_key, max_tokens=max_tokens,
            timeout_seconds=effective_timeout, options=provider.completion_options(model_id, direct=direct),
        )
