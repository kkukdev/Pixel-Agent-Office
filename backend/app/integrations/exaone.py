from app.integrations.chat_completions import complete_chat_text
from app.integrations.llm import ChatMessage, LLMProviderError


K_EXAONE_MODEL_ID = "k-exaone_v2.5"
CHAT_COMPLETIONS_URL = "https://api.exaone.ai/v1/chat/completions"


class ExaoneProvider:
    label = "LG K-EXAONE 2.5"
    api_key_env = "EXAONE_API_KEY"
    review_tool_action = "exaone.generate_review"
    probe_max_tokens = 1024

    def list_models(self, *, api_key: str) -> list[str]:
        """LG의 텍스트 대화 문서에서 지원하는 모델 ID를 제공한다."""
        return [K_EXAONE_MODEL_ID]

    def completion_options(self, model_id: str, *, direct: bool) -> dict[str, object]:
        # 추론 토큰도 출력 한도에 포함되므로 제한된 응답 예산에서 추론 강도를 낮춘다.
        return {"reasoning_effort": "low"}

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
        if model_id != K_EXAONE_MODEL_ID:
            raise LLMProviderError("invalid_request", f"LG EXAONE 모델 ID는 {K_EXAONE_MODEL_ID}를 사용해 주세요.")
        return complete_chat_text(
            CHAT_COMPLETIONS_URL, provider="EXAONE", api_key=api_key, timeout_seconds=timeout_seconds,
            payload={**options, "model": model_id, "messages": messages, "max_tokens": max_tokens, "stream": False},
        )
