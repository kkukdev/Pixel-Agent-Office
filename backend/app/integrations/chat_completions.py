import httpx2

from app.integrations.llm import LLMProviderError


def complete_chat_text(
    url: str,
    *,
    provider: str,
    api_key: str,
    payload: dict[str, object],
    timeout_seconds: float,
) -> str:
    """호환 API에 요청하고 최종 답변만 사용해 추론 과정과 구분한다."""
    try:
        response = httpx2.post(
            url, headers={"Authorization": f"Bearer {api_key}"}, json=payload, timeout=timeout_seconds,
        )
    except httpx2.TimeoutException:
        raise LLMProviderError("timeout", f"{provider} API 응답 시간이 초과됐습니다.", retryable=True) from None
    except httpx2.RequestError:
        raise LLMProviderError("connection", f"{provider} API에 연결할 수 없습니다.", retryable=True) from None

    if response.status_code in {401, 403}:
        raise LLMProviderError("authentication", f"{provider} API 키 또는 접근 권한을 확인해 주세요.")
    if response.status_code == 429:
        raise LLMProviderError("rate_limit", f"{provider} API 요청 한도에 도달했습니다.", retryable=True)
    if response.status_code != 200:
        raise LLMProviderError(
            "upstream", f"{provider} API가 HTTP {response.status_code}를 반환했습니다.",
            retryable=response.status_code in {500, 502, 503, 504},
        )

    try:
        choice = response.json()["choices"][0]
        if choice.get("finish_reason") == "length":
            raise LLMProviderError("incomplete_response", "모델 응답이 토큰 한도에서 잘렸습니다.")
        content = choice["message"]["content"]
    except (AttributeError, ValueError, KeyError, IndexError, TypeError):
        raise LLMProviderError("invalid_response", f"{provider} 응답 형식을 확인할 수 없습니다.") from None
    if not isinstance(content, str) or not content.strip():
        raise LLMProviderError("invalid_response", f"{provider} 응답에 최종 텍스트가 없습니다.")
    return content.strip()
