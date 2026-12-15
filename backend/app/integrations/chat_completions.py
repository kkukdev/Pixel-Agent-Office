import httpx2

from app.integrations.llm import LLMProviderError


def post_provider_json(
    url: str,
    *,
    provider: str,
    headers: dict[str, str],
    payload: dict[str, object],
    timeout_seconds: float,
) -> httpx2.Response:
    """공급자 엔드포인트로 JSON POST 요청을 보내고 네트워크 오류를 공통 예외로 변환한다."""
    try:
        return httpx2.post(url, headers=headers, json=payload, timeout=timeout_seconds)
    except httpx2.TimeoutException:
        raise LLMProviderError("timeout", f"{provider} API 응답 시간이 초과됐습니다.", retryable=True) from None
    except httpx2.RequestError:
        raise LLMProviderError("connection", f"{provider} API에 연결할 수 없습니다.", retryable=True) from None


def extract_data_model_ids(payload: object) -> list[str]:
    """OpenAI 호환 모델 목록 응답(`data[].id`)에서 정렬된 고유 모델 ID를 추출한다."""
    if not isinstance(payload, dict):
        raise ValueError
    entries = payload["data"]
    if not isinstance(entries, list):
        raise ValueError
    return sorted({entry["id"] for entry in entries if isinstance(entry, dict) and isinstance(entry.get("id"), str)})


def complete_chat_text(
    url: str,
    *,
    provider: str,
    api_key: str,
    payload: dict[str, object],
    timeout_seconds: float,
) -> str:
    """호환 API에 요청하고 최종 답변만 사용해 추론 과정과 구분한다."""
    response = post_provider_json(
        url,
        provider=provider,
        headers={"Authorization": f"Bearer {api_key}"},
        payload=payload,
        timeout_seconds=timeout_seconds,
    )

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
