"""작업 권한 모드(A/B/C)별 리뷰 도구 허용 정책 검증 모듈"""

from typing import Final, Literal


PermissionMode = Literal["A", "B", "C"]
DEFAULT_PERMISSION_MODE: Final[PermissionMode] = "B"
RUNNER_READ_ACTION = "runner.workspace_read"


def runner_read_requires_approval(mode: PermissionMode) -> bool:
    """작업 범위 읽기만 허용하고 A 모드에는 명시적 승인 요구"""
    if mode not in ("A", "B", "C"):
        raise ValueError("지원하지 않는 Runner 권한 모드입니다.")
    return mode == "A"


class ReviewToolPermissionError(RuntimeError):
    """지정된 권한 모드 또는 단일 저장소 범위 위반 시 발생하는 예외"""


# Developer 리뷰에 허용된 도구 행동과 각 행동을 사용할 수 있는 권한 모드 매핑
_REVIEW_ACTION_MODES: dict[str, tuple[PermissionMode, ...]] = {
    "github.read_pull_request_diff": ("A", "B", "C"),
    "github.read_pull_request_files": ("A", "B", "C"),
    "github.publish_pull_request_review": ("B", "C"),
    "web.search": ("A", "B", "C"),
    "nvidia.generate_review": ("A", "B", "C"),
    "openai.generate_review": ("A", "B", "C"),
    "gemini.generate_review": ("A", "B", "C"),
    "exaone.generate_review": ("A", "B", "C"),
}

# 역할 명령·정기 리서치 등 공용 작업에 허용된 외부 도구 권한 모드 매핑
_GENERAL_ACTION_MODES: dict[str, tuple[PermissionMode, ...]] = {
    "web.search": ("A", "B", "C"),
}


def require_web_search_permission(permission_mode: PermissionMode) -> None:
    """웹 검색(`web.search`) 행동이 작업의 권한 모드에서 허용되는지 검증

    Args:
        permission_mode: 작업에 지정된 권한 모드(`A`, `B`, `C`)

    Raises:
        ReviewToolPermissionError: 해당 권한 모드에서 웹 검색이 허용되지 않을 때 발생
    """
    if permission_mode not in _GENERAL_ACTION_MODES.get("web.search", ()):
        raise ReviewToolPermissionError("작업의 권한 모드에서 웹 검색을 사용할 수 없습니다.")


def require_review_tool_permission(
    action: str,
    *,
    permission_mode: PermissionMode,
    target_repo_id: int,
    requested_repo_id: int,
) -> None:
    """리뷰 도구 행동이 작업의 권한 모드 및 단일 저장소 범위에 부합하는지 검증

    Args:
        action: 실행하려는 도구 액션 식별자
        permission_mode: 작업에 지정된 권한 모드(`A`, `B`, `C`)
        target_repo_id: 작업에 허용된 단일 대상 저장소 ID
        requested_repo_id: 도구 호출이 대상으로 삼은 저장소 ID

    Raises:
        ReviewToolPermissionError: 저장소 범위 이탈 또는 모드 미허용 시 발생
    """
    if requested_repo_id != target_repo_id:
        raise ReviewToolPermissionError("작업에 지정된 저장소 범위를 벗어났습니다.")

    if permission_mode not in _REVIEW_ACTION_MODES.get(action, ()):
        raise ReviewToolPermissionError("작업의 권한 모드에서 이 리뷰 도구 행동을 사용할 수 없습니다.")
