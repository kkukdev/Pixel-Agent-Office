"""LLM 공급자 레지스트리 및 공통 호출·키 검증 진입점 모듈"""

from contextlib import nullcontext

from app.infrastructure.llm.exaone import K_EXAONE_MODEL_ID, ExaoneProvider
from app.infrastructure.llm.gemini import GeminiProvider
from app.infrastructure.llm.llm import ChatMessage, LLMProvider, LLMProviderError
from app.infrastructure.llm.nvidia import NvidiaProvider
from app.infrastructure.llm.openai_api import OpenAIProvider
from app.infrastructure.llm.provider_secrets import read_provider_key
from app.core.operational_log import is_external_request_traced, trace_external_request


DEFAULT_PROVIDER_ID = "nvidia"
DEFAULT_LLM_TIMEOUT_SECONDS = 300.0
PROBE_LLM_TIMEOUT_SECONDS = 120.0
PROVIDER_LLM_TIMEOUT_SECONDS: dict[str, float] = {
    "exaone": 3600.0,
}
# EXAONE은 추론과 최종 답변에 동일한 생성 토큰 한도 사용
PROVIDER_DEFAULT_MAX_TOKENS: dict[str, int] = {
    "exaone": 8192,
}

LLM_PROVIDERS: dict[str, LLMProvider] = {
    DEFAULT_PROVIDER_ID: NvidiaProvider(),
    "openai": OpenAIProvider(),
    "gemini": GeminiProvider(),
    "exaone": ExaoneProvider(),
}


def provider_has_key(provider_id: str) -> bool:
    """지정 공급자의 API 키 설정 여부 반환"""
    return bool(read_provider_key(LLM_PROVIDERS[provider_id].api_key_env))


def require_provider_key(provider_id: str) -> str:
    """지정 공급자의 API 키 조회 및 미설정 시 오류 발생

    Args:
        provider_id: 공급자 식별자

    Returns:
        공백이 제거된 API 키 문자열

    Raises:
        LLMProviderError: API 키 미설정 시 configuration 오류 발생
    """
    key_env = LLM_PROVIDERS[provider_id].api_key_env
    key = read_provider_key(key_env)
    if not key:
        raise LLMProviderError("configuration", f"{key_env}를 설정해 주세요.")
    return key


def list_provider_models(provider_id: str) -> list[str]:
    """저장된 키를 사용해 지정 공급자의 사용 가능한 모델 목록 조회"""
    return LLM_PROVIDERS[provider_id].list_models(api_key=require_provider_key(provider_id))


def resolve_llm_timeout_seconds(
    provider_id: str,
    default: float = DEFAULT_LLM_TIMEOUT_SECONDS,
) -> float:
    """공급자 특성에 맞는 기본 텍스트 생성 제한 시간(초) 반환"""
    return PROVIDER_LLM_TIMEOUT_SECONDS.get(provider_id, default)


def resolve_model_max_tokens(
    provider_id: str,
    configured_max_tokens: int | None,
    *,
    default: int,
) -> int:
    """역할 모델의 max_tokens 우선 적용 및 미설정 시 공급자·작업 기본값 반환"""
    if configured_max_tokens is not None:
        return configured_max_tokens
    return PROVIDER_DEFAULT_MAX_TOKENS.get(provider_id, default)


def validate_provider_key(provider_id: str, api_key: str) -> None:
    """저장 전 새 API 키의 공급자 인증 유효성 확인

    Args:
        provider_id: 검증할 공급자 식별자
        api_key: 검증할 API 키 원문

    Raises:
        LLMProviderError: 인증 실패·네트워크 오류 등 검증 불가 시 발생
    """
    provider = LLM_PROVIDERS[provider_id]
    if provider_id == "exaone":
        # EXAONE 모델 목록은 고정값이라 실제 텍스트 요청으로 인증 확인
        try:
            provider.complete_text(
                K_EXAONE_MODEL_ID, [{"role": "user", "content": "Reply briefly with OK."}],
                api_key=api_key, max_tokens=provider.probe_max_tokens,
                timeout_seconds=PROBE_LLM_TIMEOUT_SECONDS,
                options=provider.completion_options(K_EXAONE_MODEL_ID, direct=True),
            )
        except LLMProviderError as error:
            # 공급자가 요청을 수락해 생성을 시작한 상태면 키 유효성 확인 완료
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
    timeout_seconds: float | None = None,
    direct: bool = False,
    task_id: str | None = None,
    gemini_response_schema: dict[str, object] | None = None,
) -> str:
    """공급자 레지스트리를 통해 텍스트 생성 요청 실행 및 외부 요청 추적

    Args:
        provider_id: 공급자 식별자
        model_id: 호출할 모델 ID
        messages: 대화 메시지 목록
        max_tokens: 최대 생성 토큰 수
        timeout_seconds: 요청 제한 시간(초), None이면 공급자 기본값 사용
        direct: 추론 최소화 등 직접 응답 옵션 적용 여부
        task_id: 외부 요청 운영 로그에 연결할 작업 ID
        gemini_response_schema: Gemini 생성 요청에만 적용할 JSON 응답 스키마

    Returns:
        모델이 반환한 최종 텍스트 문자열
    """
    if gemini_response_schema is not None and provider_id != "gemini":
        raise LLMProviderError("invalid_request", "Gemini 응답 스키마는 Gemini API에만 지정할 수 있습니다.")
    provider = LLM_PROVIDERS[provider_id]
    api_key = require_provider_key(provider_id)
    effective_timeout = (
        resolve_llm_timeout_seconds(provider_id)
        if timeout_seconds is None
        else timeout_seconds
    )
    should_trace = task_id is not None and not is_external_request_traced()
    trace_ctx = (
        trace_external_request(
            task_id, provider_id, "generate_text", provider=provider_id, model_id=model_id
        )
        if should_trace
        else nullcontext()
    )
    with trace_ctx:
        options = provider.completion_options(model_id, direct=direct)
        if gemini_response_schema is not None:
            options = {**options, "responseMimeType": "application/json", "responseJsonSchema": gemini_response_schema}
        return provider.complete_text(
            model_id, messages, api_key=api_key, max_tokens=max_tokens,
            timeout_seconds=effective_timeout, options=options,
        )
