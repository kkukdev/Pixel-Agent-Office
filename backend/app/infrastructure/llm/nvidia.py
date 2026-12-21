"""NVIDIA Build LLM 공급자 연동 모듈"""

import httpx2

from app.infrastructure.llm.chat_completions import complete_chat_text, extract_data_model_ids
from app.infrastructure.llm.llm import ChatMessage, LLMProviderError


CHAT_COMPLETIONS_URL = "https://integrate.api.nvidia.com/v1/chat/completions"
MODELS_URL = "https://integrate.api.nvidia.com/v1/models"
NEMOTRON_LIGHTNING_MODEL = "nvidia/nemotron-3.5-lightning-30b-a3b"


class NvidiaProvider:
    """NVIDIA Build API 기반 LLM 공급자 구현체"""

    label = "NVIDIA Build"
    api_key_env = "NVIDIA_API_KEY"
    review_tool_action = "nvidia.generate_review"
    probe_max_tokens = 2048

    def list_models(self, *, api_key: str) -> list[str]:
        """NVIDIA 카탈로그에서 사용 가능한 모델 ID 목록 조회"""
        try:
            response = httpx2.get(MODELS_URL, headers={"Authorization": f"Bearer {api_key}"}, timeout=30)
            if response.status_code in {401, 403}:
                raise LLMProviderError("authentication", "NVIDIA API 키 또는 접근 권한을 확인해 주세요.")
            response.raise_for_status()
            return extract_data_model_ids(response.json())
        except (httpx2.HTTPError, ValueError, KeyError, TypeError):
            raise LLMProviderError("catalog_unavailable", "NVIDIA 모델 목록을 조회하지 못했습니다.") from None

    def completion_options(self, model_id: str, *, direct: bool) -> dict[str, object]:
        """NVIDIA 모델별 추가 생성 옵션 반환"""
        # PM 계획과 리뷰에서는 Nemotron Lightning에 최종 응답만 요청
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
        """NVIDIA Build 대화 요청 실행 및 최종 응답 텍스트 반환"""
        payload: dict[str, object] = {
            "model": model_id, "messages": messages, "max_tokens": max_tokens, "stream": False,
        }
        if options.get("enable_thinking") is not None:
            payload["chat_template_kwargs"] = options

        return complete_chat_text(
            CHAT_COMPLETIONS_URL, provider="NVIDIA", api_key=api_key, payload=payload, timeout_seconds=timeout_seconds,
        )
