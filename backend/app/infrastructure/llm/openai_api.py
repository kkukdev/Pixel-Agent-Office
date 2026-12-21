"""OpenAI Responses API 기반 LLM 공급자 연동 모듈"""

import httpx2

from app.infrastructure.llm.chat_completions import extract_data_model_ids, post_provider_json
from app.infrastructure.llm.llm import ChatMessage, LLMProviderError


MODELS_URL = "https://api.openai.com/v1/models"
RESPONSES_URL = "https://api.openai.com/v1/responses"


def _check_status(status: int) -> None:
    """OpenAI API HTTP 상태 코드 검증 및 공통 오류 변환"""
    if status == 200:
        return
    if status in {401, 403}:
        raise LLMProviderError("authentication", "OpenAI API 키 또는 프로젝트 권한을 확인해 주세요.")
    if status == 429:
        raise LLMProviderError("rate_limit", "OpenAI API 요청 한도와 사용 가능 잔액을 확인해 주세요.", retryable=True)
    if status in {400, 404, 422}:
        raise LLMProviderError("invalid_request", "OpenAI에서 사용할 수 있는 텍스트 모델 ID인지 확인해 주세요.")
    raise LLMProviderError("upstream", f"OpenAI API가 HTTP {status}를 반환했습니다.", retryable=500 <= status < 600)


def _extract_response_text(payload: object) -> str:
    """OpenAI Responses JSON에서 최종 어시스턴트 출력 텍스트 추출

    Args:
        payload: 파싱된 Responses API 응답 객체

    Returns:
        결합 및 공백 정리된 최종 응답 문자열

    Raises:
        LLMProviderError: 중단·거절·형식 불일치·빈 응답 시 발생
    """
    try:
        if not isinstance(payload, dict):
            raise ValueError
        status = payload["status"]
        if status == "incomplete":
            raise LLMProviderError("incomplete_response", "OpenAI 모델의 응답이 끝나기 전에 중단됐습니다.")
        if status != "completed" or not isinstance(payload["output"], list):
            raise ValueError
        parts = []
        for item in payload["output"]:
            # 어시스턴트 메시지 항목 외 추론·도구 항목 건너뜀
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


class OpenAIProvider:
    """OpenAI API 기반 LLM 공급자 구현체"""

    label = "OpenAI"
    api_key_env = "OPENAI_API_KEY"
    review_tool_action = "openai.generate_review"
    probe_max_tokens = 2048

    def list_models(self, *, api_key: str) -> list[str]:
        """연결된 OpenAI 프로젝트에서 사용 가능한 모델 ID 목록 조회"""
        try:
            response = httpx2.get(MODELS_URL, headers={"Authorization": f"Bearer {api_key}"}, timeout=30)
        except httpx2.RequestError:
            raise LLMProviderError("catalog_unavailable", "OpenAI 모델 목록을 불러오지 못했습니다.") from None
        _check_status(response.status_code)
        try:
            return extract_data_model_ids(response.json())
        except (ValueError, KeyError, TypeError):
            raise LLMProviderError("catalog_unavailable", "OpenAI 모델 목록을 확인할 수 없습니다.") from None

    def completion_options(self, model_id: str, *, direct: bool) -> dict[str, object]:
        """OpenAI 응답 저장 비활성화 기본 옵션 반환"""
        # 모든 요청에서 API로 재조회 가능한 서버 측 응답 저장 비활성화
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
        """OpenAI Responses API 호출 및 최종 응답 텍스트 반환"""
        response = post_provider_json(
            RESPONSES_URL,
            provider="OpenAI",
            headers={"Authorization": f"Bearer {api_key}"},
            payload={**options, "model": model_id, "input": messages, "max_output_tokens": max_tokens},
            timeout_seconds=timeout_seconds,
        )
        _check_status(response.status_code)
        try:
            payload = response.json()
        except ValueError:
            raise LLMProviderError("invalid_response", "OpenAI 응답 형식을 확인할 수 없습니다.") from None
        return _extract_response_text(payload)
