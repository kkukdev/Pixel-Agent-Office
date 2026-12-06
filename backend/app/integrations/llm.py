from typing import Literal, Protocol, TypedDict


class ChatMessage(TypedDict):
    role: Literal["system", "user", "assistant"]
    content: str


class LLMProviderError(RuntimeError):
    """호출한 쪽에서 공급자 오류 코드와 재시도 가능 여부를 구분한다."""

    def __init__(self, code: str, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable


class LLMProvider(Protocol):
    label: str
    api_key_env: str
    review_tool_action: str
    probe_max_tokens: int

    def list_models(self, *, api_key: str) -> list[str]: ...

    def completion_options(self, model_id: str, *, direct: bool) -> dict[str, object]: ...

    def complete_text(
        self,
        model_id: str,
        messages: list[ChatMessage],
        *,
        api_key: str,
        max_tokens: int,
        timeout_seconds: float,
        options: dict[str, object],
    ) -> str: ...
