from hashlib import sha256
from json import dumps
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter, model_validator
from ruamel.yaml import YAML

from app.paths import PROJECT_ROOT
from app.tasks.tool_permissions import DEFAULT_PERMISSION_MODE, PermissionMode


REPOSITORIES_PATH = PROJECT_ROOT / "config" / "repos.yaml"


ReviewAction = Literal["opened", "reopened", "synchronize", "ready_for_review"]
ReviewPublishMode = Literal["internal", "github", "both"]
FilterValue = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class AutoReviewPolicy(BaseModel):
    """서명된 GitHub 웹훅에서 자동 리뷰를 등록하는 저장소별 조건."""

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
        if self.enabled and self.permission_mode == "C" and not self.confirm_autonomous:
            raise ValueError("PR 자동 리뷰에서 권한 모드 C 사용을 확인해 주세요.")
        return self

    def snapshot(self) -> tuple[str, str]:
        """동일한 정책에서는 설정 목록 순서에 관계없이 같은 버전을 생성한다."""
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
    """
    오피스 프로젝트와 GitHub 저장소 및 App 설치의 연결 정보
    """
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    project_id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    repo_id: int = Field(gt=0, le=2**63 - 1)
    installation_id: int = Field(gt=0)
    auto_review: AutoReviewPolicy = Field(default_factory=AutoReviewPolicy)
    review_publish_mode: ReviewPublishMode = "internal"


_repository_list = TypeAdapter(list[AllowedRepository])


def load_allowed_repositories(path: Path = REPOSITORIES_PATH) -> dict[str, AllowedRepository]:
    """
    저장소 설정을 검증하고 프로젝트 ID로 조회할 수 있게 반환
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
