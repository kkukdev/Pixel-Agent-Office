import httpx2

from app.integrations.llm import ChatMessage, LLMProviderError


MODELS_URL = "https://api.openai.com/v1/models"
RESPONSES_URL = "https://api.openai.com/v1/responses"


def _check_status(status: int) -> None:
    if status == 200:
        return
    if status in {401, 403}:
        raise LLMProviderError("authentication", "OpenAI API 키 또는 프로젝트 권한을 확인해 주세요.")
    if status == 429:
        raise LLMProviderError("rate_limit", "OpenAI API 요청 한도와 사용 가능 잔액을 확인해 주세요.", retryable=True)
    if status in {400, 404, 422}:
        raise LLMProviderError("invalid_request", "OpenAI에서 사용할 수 있는 텍스트 모델 ID인지 확인해 주세요.")
    raise LLMProviderError("upstream", f"OpenAI API가 HTTP {status}를 반환했습니다.", retryable=500 <= status < 600)


class OpenAIProvider:
    label = "OpenAI"
    api_key_env = "OPENAI_API_KEY"
    review_tool_action = "openai.generate_review"
    probe_max_tokens = 2048

    def list_models(self, *, api_key: str) -> list[str]:
        """연결된 OpenAI 프로젝트에서 조회한 모델 ID를 반환한다."""
        try:
            response = httpx2.get(MODELS_URL, headers={"Authorization": f"Bearer {api_key}"}, timeout=30)
        except httpx2.RequestError:
            raise LLMProviderError("catalog_unavailable", "OpenAI 모델 목록을 불러오지 못했습니다.") from None
        _check_status(response.status_code)
        try:
            entries = response.json()["data"]
            if not isinstance(entries, list):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            raise LLMProviderError("catalog_unavailable", "OpenAI 모델 목록을 확인할 수 없습니다.") from None
        return sorted({entry["id"] for entry in entries if isinstance(entry, dict) and isinstance(entry.get("id"), str)})

    def completion_options(self, model_id: str, *, direct: bool) -> dict[str, object]:
        # 모든 요청에서 API로 다시 조회할 수 있는 응답 저장을 끈다.
        return {"store": False}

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
        try:
            response = httpx2.post(
                RESPONSES_URL,
                headers={"Authorization": f"Bearer {api_key}"},
                json={**options, "model": model_id, "input": messages, "max_output_tokens": max_tokens},
                timeout=timeout_seconds,
            )
        except httpx2.TimeoutException:
            raise LLMProviderError("timeout", "OpenAI API 응답 시간이 초과됐습니다.", retryable=True) from None
        except httpx2.RequestError:
            raise LLMProviderError("connection", "OpenAI API에 연결할 수 없습니다.", retryable=True) from None
        _check_status(response.status_code)

        try:
            payload = response.json()
            status = payload["status"]
            if status == "incomplete":
                raise LLMProviderError("incomplete_response", "OpenAI 모델의 응답이 끝나기 전에 중단됐습니다.")
            if status != "completed" or not isinstance(payload["output"], list):
                raise ValueError
            parts = []
            for item in payload["output"]:
                if item["type"] != "message" or item["role"] != "assistant":
                    continue
                if not isinstance(item["content"], list):
                    raise ValueError
                for content in item["content"]:
                    if content["type"] == "refusal":
                        raise LLMProviderError("refusal", "OpenAI 모델이 요청에 대한 응답을 거절했습니다.")
                    if content["type"] == "output_text" and isinstance(content.get("text"), str):
                        parts.append(content["text"])
        except (ValueError, KeyError, TypeError):
            raise LLMProviderError("invalid_response", "OpenAI 응답 형식을 확인할 수 없습니다.") from None

        result = "".join(parts).strip()
        if not result:
            raise LLMProviderError("invalid_response", "OpenAI 응답에 최종 텍스트가 없습니다.")
        return result
