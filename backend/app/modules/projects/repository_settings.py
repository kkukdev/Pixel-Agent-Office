"""허용 GitHub 저장소 목록 및 자동 PR 리뷰 정책 설정 로드 모듈"""

from hashlib import sha256
from json import dumps
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter, model_validator
from ruamel.yaml import YAML

from app.core.paths import PROJECT_ROOT
from app.modules.permissions.tool_permissions import DEFAULT_PERMISSION_MODE, PermissionMode


REPOSITORIES_PATH = PROJECT_ROOT / "config" / "repos.yaml"


ReviewAction = Literal["opened", "reopened", "synchronize", "ready_for_review"]
ReviewPublishMode = Literal["internal", "github", "both"]
FilterValue = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class AutoReviewPolicy(BaseModel):
    """서명된 GitHub 웹훅 수신 시 자동 리뷰 등록 조건 모델"""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    enabled: bool = False
    actions: list[ReviewAction] = Field(default_factory=lambda: ["opened", "synchronize", "ready_for_review"])
    include_drafts: bool = False
    base_branches: list[FilterValue] = Field(default_factory=list)
    authors: list[FilterValue] = Field(default_factory=list)
    required_labels: list[FilterValue] = Field(default_factory=list)
    permission_mode: PermissionMode = DEFAULT_PERMISSION_MODE
    confirm_autonomous: bool = False

    @model_validator(mode="after")
    def validate_autonomous_mode(self) -> "AutoReviewPolicy":
        """자동 리뷰 활성화 시 자율 권한 모드(C) 명시 확인 검증

        Returns:
            검증을 통과한 `AutoReviewPolicy` 인스턴스

        Raises:
            ValueError: 자동 리뷰에 권한 모드 C 사용 시 `confirm_autonomous` 미동의 경우 발생
        """
        if self.enabled and self.permission_mode == "C" and not self.confirm_autonomous:
            raise ValueError("PR 자동 리뷰에서 권한 모드 C 사용을 확인해 주세요.")
        return self

    def snapshot(self) -> tuple[str, str]:
        """목록 순서에 무관한 정규화 정책 스냅샷 해시와 JSON 본문 생성

        Returns:
            `(sha256_hex, canonical_json)` 튜플
        """
        payload = dumps({
            "actions": sorted(set(self.actions)),
            "include_drafts": self.include_drafts,
            "base_branches": sorted(set(self.base_branches)),
            "authors": sorted({author.casefold() for author in self.authors}),
            "required_labels": sorted({label.casefold() for label in self.required_labels}),
            "permission_mode": self.permission_mode,
        }, sort_keys=True, separators=(",", ":"))
        return sha256(payload.encode("utf-8")).hexdigest(), payload


class AllowedRepository(BaseModel):
    """오피스 프로젝트와 GitHub 저장소·App 설치 매핑 모델"""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    project_id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    repo_id: int = Field(gt=0, le=2**63 - 1)
    installation_id: int = Field(gt=0)
    auto_review: AutoReviewPolicy = Field(default_factory=AutoReviewPolicy)
    review_publish_mode: ReviewPublishMode = "internal"
    workspace_checkout: bool = False
    # 운영자가 준비한 로컬 이미지 ID가 있는 프로젝트만 정적 빌드 승인 가능
    preview_builder_image_id: Annotated[str, Field(pattern=r"^sha256:[a-f0-9]{64}$")] | None = None


_repository_list = TypeAdapter(list[AllowedRepository])


def load_allowed_repositories(path: Path = REPOSITORIES_PATH) -> dict[str, AllowedRepository]:
    """허용 저장소 YAML 설정 검증 및 프로젝트 ID 기준 매핑 반환

    Args:
        path: 저장소 설정 파일 경로

    Returns:
        `project_id`를 키로 하는 `AllowedRepository` 딕셔너리

    Raises:
        ValueError: `project_id` 또는 `repo_id` 중복 정의 시 발생
    """
    with path.open(encoding="utf-8") as config_file:
        data = YAML(typ="safe", pure=True).load(config_file)

    repositories = _repository_list.validate_python(data)
    by_project_id = {repo.project_id: repo for repo in repositories}

    if len(by_project_id) != len(repositories):
        raise ValueError("저장소 설정에 중복된 project_id가 있습니다.")

    if len({repo.repo_id for repo in repositories}) != len(repositories):
        raise ValueError("저장소 설정에 중복된 repo_id가 있습니다.")

    return by_project_id
