import httpx2

from app.integrations.chat_completions import complete_chat_text
from app.integrations.llm import ChatMessage, LLMProviderError


CHAT_COMPLETIONS_URL = "https://integrate.api.nvidia.com/v1/chat/completions"
MODELS_URL = "https://integrate.api.nvidia.com/v1/models"
NEMOTRON_LIGHTNING_MODEL = "nvidia/nemotron-3.5-lightning-30b-a3b"


class NvidiaProvider:
    label = "NVIDIA Build"
    api_key_env = "NVIDIA_API_KEY"
    review_tool_action = "nvidia.generate_review"
    probe_max_tokens = 2048

    def list_models(self, *, api_key: str) -> list[str]:
        """NVIDIA 카탈로그에서 모델 ID만 반환한다."""
        try:
            response = httpx2.get(MODELS_URL, headers={"Authorization": f"Bearer {api_key}"}, timeout=30)
            if response.status_code in {401, 403}:
                raise LLMProviderError("authentication", "NVIDIA API 키 또는 접근 권한을 확인해 주세요.")
            response.raise_for_status()
            models = response.json()["data"]
            if not isinstance(models, list):
                raise ValueError
            return sorted({model["id"] for model in models if isinstance(model, dict) and isinstance(model.get("id"), str)})
        except (httpx2.HTTPError, ValueError, KeyError, TypeError):
            raise LLMProviderError("catalog_unavailable", "NVIDIA 모델 목록을 조회하지 못했습니다.") from None

    def completion_options(self, model_id: str, *, direct: bool) -> dict[str, object]:
        # PM 계획과 리뷰에서는 Nemotron Lightning에 최종 응답만 요청한다.
        return {"enable_thinking": False if direct and model_id == NEMOTRON_LIGHTNING_MODEL else None}

    def complete_text(
        self,
        model_id: str,
        messages: list[ChatMessage],
        *,
        api_key: str,
        max_tokens: int,
        timeout_seconds: float,
        options: dict[str, object],
    ) -> str:
        """NVIDIA Build에 대화를 보내고 모델의 최종 응답 텍스트를 반환한다."""
        payload: dict[str, object] = {
            "model": model_id, "messages": messages, "max_tokens": max_tokens, "stream": False,
        }
        if options.get("enable_thinking") is not None:
            payload["chat_template_kwargs"] = options

        return complete_chat_text(
            CHAT_COMPLETIONS_URL, provider="NVIDIA", api_key=api_key, payload=payload, timeout_seconds=timeout_seconds,
        )
