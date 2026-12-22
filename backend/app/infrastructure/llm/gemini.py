"""Google Gemini API 기반 LLM 공급자 연동 모듈"""

import re

import httpx2

from app.infrastructure.llm.chat_completions import post_provider_json
from app.infrastructure.llm.llm import ChatMessage, LLMProviderError


MODELS_URL = "https://generativelanguage.googleapis.com/v1beta/models"
_MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,199}")
_REFUSAL_FINISH_REASONS = frozenset({
    "SAFETY",
    "RECITATION",
    "BLOCKLIST",
    "PROHIBITED_CONTENT",
    "SPII",
    "MODEL_ARMOR",
})


def normalize_gemini_model_id(model_id: str) -> str:
    """`models/` 접두사를 제거하고 Gemini 모델 ID 형식 정규화

    Args:
        model_id: 리소스 이름 또는 원시 모델 ID

    Returns:
        정규화된 Gemini 모델 ID

    Raises:
        ValueError: 허용된 문자·길이 규칙에 맞지 않는 모델 ID인 경우 발생
    """
    name = model_id.removeprefix("models/")
    if not _MODEL_ID.fullmatch(name):
        raise ValueError("유효한 Google Gemini 모델 ID를 입력해 주세요.")
    return name


def _check_status(status: int) -> None:
    """Gemini API HTTP 상태 코드 검증 및 공통 오류 변환"""
    if status == 200:
        return
    if status in {401, 403}:
        raise LLMProviderError("authentication", "Google AI Studio API 키와 프로젝트 권한을 확인해 주세요.")
    if status == 429:
        raise LLMProviderError("rate_limit", "Gemini API 요청 한도와 프로젝트 할당량을 확인해 주세요.", retryable=True)
    if status == 400:
        raise LLMProviderError("invalid_request", "Gemini API 키 또는 모델 ID와 입력 조건을 확인해 주세요.")
    if status == 404:
        raise LLMProviderError("invalid_request", "텍스트 생성을 지원하는 Gemini 모델 ID를 확인해 주세요.")
    raise LLMProviderError("upstream", f"Gemini API가 HTTP {status}를 반환했습니다.", retryable=500 <= status < 600)


def _extract_response_text(data: object) -> str:
    """Gemini `generateContent` 응답 JSON에서 추론 파트를 제외한 최종 텍스트 추출

    Args:
        data: 파싱된 Gemini API 응답 객체

    Returns:
        결합 및 공백 정리된 최종 응답 문자열

    Raises:
        LLMProviderError: 차단·토큰 잘림·조기 종료·형식 불일치·빈 응답 시 발생
    """
    try:
        if not isinstance(data, dict):
            raise ValueError
        if data.get("promptFeedback", {}).get("blockReason"):
            raise LLMProviderError("refusal", "Gemini 모델이 요청에 대한 응답을 거절했습니다.")
        candidate = data["candidates"][0]
        finish_reason = candidate["finishReason"]
        if finish_reason == "MAX_TOKENS":
            raise LLMProviderError("incomplete_response", "Gemini 모델 응답이 토큰 한도에서 잘렸습니다.")
        if finish_reason in _REFUSAL_FINISH_REASONS:
            raise LLMProviderError("refusal", "Gemini 모델이 요청에 대한 응답을 거절했습니다.")
        if finish_reason != "STOP":
            raise LLMProviderError("incomplete_response", "Gemini 모델의 응답이 끝나기 전에 중단됐습니다.")
        parts = candidate["content"]["parts"]
        if not isinstance(parts, list):
            raise ValueError
        # thought 플래그가 켜진 추론 파트는 제외하고 최종 출력 텍스트만 결합
        result = "".join(
            part["text"] for part in parts
            if isinstance(part, dict) and not part.get("thought") and isinstance(part.get("text"), str)
        ).strip()
    except (AttributeError, ValueError, KeyError, IndexError, TypeError):
        raise LLMProviderError("invalid_response", "Gemini 응답 형식을 확인할 수 없습니다.") from None
    if not result:
        raise LLMProviderError("invalid_response", "Gemini 응답에 최종 텍스트가 없습니다.")
    return result


class GeminiProvider:
    """Google Gemini API 기반 LLM 공급자 구현체"""

    label = "Google Gemini"
    api_key_env = "GEMINI_API_KEY"
    review_tool_action = "gemini.generate_review"
    probe_max_tokens = 1024

    def list_models(self, *, api_key: str) -> list[str]:
        """페이지네이션을 순회하며 `generateContent` 지원 Gemini 모델 ID 목록 조회"""
        model_ids = set()
        seen_tokens = set()
        params: dict[str, str | int] = {"pageSize": 1000}
        while True:
            try:
                response = httpx2.get(MODELS_URL, headers={"x-goog-api-key": api_key}, params=params, timeout=30)
            except httpx2.RequestError:
                raise LLMProviderError("catalog_unavailable", "Gemini 모델 목록을 불러오지 못했습니다.") from None
            _check_status(response.status_code)
            try:
                payload = response.json()
                models = payload.get("models", [])
                next_token = payload.get("nextPageToken", "")
                # 동일 페이지 토큰 재수신 시 무한 루프 방지
                if not isinstance(models, list) or not isinstance(next_token, str) or next_token in seen_tokens:
                    raise ValueError
            except (AttributeError, ValueError):
                raise LLMProviderError("catalog_unavailable", "Gemini 모델 목록을 확인할 수 없습니다.") from None

            for model in models:
                if not isinstance(model, dict):
                    continue
                name = model.get("name")
                methods = model.get("supportedGenerationMethods")
                if isinstance(name, str) and isinstance(methods, list) and "generateContent" in methods:
                    try:
                        model_ids.add(normalize_gemini_model_id(name))
                    except ValueError:
                        continue

            if not next_token:
                return sorted(model_ids)
            seen_tokens.add(next_token)
            params["pageToken"] = next_token

    def completion_options(self, model_id: str, *, direct: bool) -> dict[str, object]:
        """Gemini 기본 생성 옵션 반환"""
        return {}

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
        """Gemini `generateContent` 호출 및 최종 응답 텍스트 반환"""
        try:
            model_id = normalize_gemini_model_id(model_id)
        except ValueError as error:
            raise LLMProviderError("invalid_request", str(error)) from None

        # system 메시지는 systemInstruction으로 분리하고 대화 역할은 user/model로 매핑
        payload: dict[str, object] = {
            "contents": [
                {"role": "model" if message["role"] == "assistant" else "user", "parts": [{"text": message["content"]}]}
                for message in messages if message["role"] != "system"
            ],
            "generationConfig": {**options, "maxOutputTokens": max_tokens},
        }
        instructions = [{"text": message["content"]} for message in messages if message["role"] == "system"]
        if instructions:
            payload["systemInstruction"] = {"parts": instructions}

        response = post_provider_json(
            f"{MODELS_URL}/{model_id}:generateContent",
            provider="Gemini",
            headers={"x-goog-api-key": api_key},
            payload=payload,
            timeout_seconds=timeout_seconds,
        )
        _check_status(response.status_code)
        try:
            data = response.json()
        except ValueError:
            raise LLMProviderError("invalid_response", "Gemini 응답 형식을 확인할 수 없습니다.") from None
        return _extract_response_text(data)
