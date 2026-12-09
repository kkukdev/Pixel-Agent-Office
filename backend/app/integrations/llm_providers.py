from contextlib import nullcontext

from app.integrations.exaone import K_EXAONE_MODEL_ID, ExaoneProvider
from app.integrations.gemini import GeminiProvider
from app.integrations.llm import ChatMessage, LLMProvider, LLMProviderError
from app.integrations.nvidia import NvidiaProvider
from app.integrations.openai_api import OpenAIProvider
from app.integrations.provider_secrets import read_provider_key
from app.operational_log import trace_external_request


DEFAULT_PROVIDER_ID = "nvidia"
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


def validate_provider_key(provider_id: str, api_key: str) -> None:
    """저장하기 전에 새 키로 해당 공급자에 인증한다."""
    provider = LLM_PROVIDERS[provider_id]
    if provider_id == "exaone":
        # EXAONE 모델 목록은 고정 값이라 실제 텍스트 요청으로 인증을 확인한다.
        try:
            provider.complete_text(
                K_EXAONE_MODEL_ID, [{"role": "user", "content": "Reply briefly with OK."}],
                api_key=api_key, max_tokens=provider.probe_max_tokens, timeout_seconds=30.0,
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
    timeout_seconds: float = 30.0,
    direct: bool = False,
    task_id: str | None = None,
) -> str:
    provider = LLM_PROVIDERS[provider_id]
    api_key = require_provider_key(provider_id)
    with trace_external_request(task_id, provider_id, "generate_text") if task_id is not None else nullcontext():
        return provider.complete_text(
            model_id, messages, api_key=api_key, max_tokens=max_tokens,
            timeout_seconds=timeout_seconds, options=provider.completion_options(model_id, direct=direct),
        )
