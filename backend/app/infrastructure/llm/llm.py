"""LLM 공급자 공통 프로토콜, 메시지 타입, 오류 정의 모듈"""

from typing import Literal, Protocol, TypedDict


class ChatMessage(TypedDict):
    """LLM 대화 요청 메시지 형식"""

    role: Literal["system", "user", "assistant"]
    content: str


class LLMProviderError(RuntimeError):
    """공급자 오류 코드와 재시도 가능 여부를 함께 전달하는 공통 예외"""

    def __init__(self, code: str, message: str, *, retryable: bool = False) -> None:
        """공급자 오류 초기화

        Args:
            code: 내부 오류 분류 코드
            message: 사용자·로그 안내 메시지
            retryable: 폴백·재시도 대상 여부
        """
        super().__init__(message)
        self.code = code
        self.retryable = retryable


class LLMProvider(Protocol):
    """외부 LLM 공급자 구현체가 만족해야 하는 공통 인터페이스"""

    label: str
    api_key_env: str
    review_tool_action: str
    probe_max_tokens: int

    def list_models(self, *, api_key: str) -> list[str]:
        """공급자에서 사용 가능한 모델 ID 목록 조회"""
        ...

    def completion_options(self, model_id: str, *, direct: bool) -> dict[str, object]:
        """모델 및 호출 용도에 맞는 공급자별 추가 요청 옵션 반환"""
        ...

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
        """대화 메시지를 전송하고 최종 응답 텍스트 반환"""
        ...
