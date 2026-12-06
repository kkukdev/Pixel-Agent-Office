from typing import Final, Literal


PermissionMode = Literal["A", "B", "C"]
DEFAULT_PERMISSION_MODE: Final[PermissionMode] = "B"


class ReviewToolPermissionError(RuntimeError):
    """작업에 지정된 권한이나 저장소 범위에서 도구를 실행할 수 없다."""


# Developer 리뷰에 허용된 도구 행동과 각 행동을 사용할 수 있는 모드
_REVIEW_ACTION_MODES: dict[str, tuple[PermissionMode, ...]] = {
    "github.read_pull_request_diff": ("A", "B", "C"),
    "github.read_pull_request_files": ("A", "B", "C"),
    "github.publish_pull_request_review": ("B", "C"),
    "nvidia.generate_review": ("A", "B", "C"),
    "openai.generate_review": ("A", "B", "C"),
    "gemini.generate_review": ("A", "B", "C"),
    "exaone.generate_review": ("A", "B", "C"),
}


def require_review_tool_permission(
    action: str,
    *,
    permission_mode: PermissionMode,
    target_repo_id: int,
    requested_repo_id: int,
) -> None:
    """리뷰 도구 행동이 저장된 모드와 작업의 단일 저장소 범위에 맞는지 검사한다."""
    if requested_repo_id != target_repo_id:
        raise ReviewToolPermissionError("작업에 지정된 저장소 범위를 벗어났습니다.")

    if permission_mode not in _REVIEW_ACTION_MODES.get(action, ()):
        raise ReviewToolPermissionError("작업의 권한 모드에서 이 리뷰 도구 행동을 사용할 수 없습니다.")
