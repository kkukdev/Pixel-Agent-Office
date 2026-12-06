import os

from app.integrations.exaone import ExaoneProvider
from app.integrations.gemini import GeminiProvider
from app.integrations.llm import ChatMessage, LLMProvider, LLMProviderError
from app.integrations.nvidia import NvidiaProvider
from app.integrations.openai_api import OpenAIProvider


DEFAULT_PROVIDER_ID = "nvidia"
LLM_PROVIDERS: dict[str, LLMProvider] = {
    DEFAULT_PROVIDER_ID: NvidiaProvider(),
    "openai": OpenAIProvider(),
    "gemini": GeminiProvider(),
    "exaone": ExaoneProvider(),
}


def provider_has_key(provider_id: str) -> bool:
    return bool(os.getenv(LLM_PROVIDERS[provider_id].api_key_env, "").strip())


def require_provider_key(provider_id: str) -> str:
    key_env = LLM_PROVIDERS[provider_id].api_key_env
    key = os.getenv(key_env, "").strip()
    if not key:
        raise LLMProviderError("configuration", f"{key_env}를 설정해 주세요.")
    return key


def list_provider_models(provider_id: str) -> list[str]:
    return LLM_PROVIDERS[provider_id].list_models(api_key=require_provider_key(provider_id))


def complete_model_text(
    provider_id: str,
    model_id: str,
    messages: list[ChatMessage],
    *,
    max_tokens: int,
    timeout_seconds: float = 30.0,
    direct: bool = False,
) -> str:
    provider = LLM_PROVIDERS[provider_id]
    return provider.complete_text(
        model_id, messages, api_key=require_provider_key(provider_id), max_tokens=max_tokens,
        timeout_seconds=timeout_seconds, options=provider.completion_options(model_id, direct=direct),
    )
