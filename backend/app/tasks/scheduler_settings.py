from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from app.paths import PROJECT_ROOT
from app.provider_settings import ModelReference, ProviderId


SCHEDULER_SETTINGS_PATH = PROJECT_ROOT / "config" / "scheduler.yaml"
DEFAULT_MAX_CONCURRENT_TASKS = 2
ModelId = Annotated[str, Field(pattern=r"^\S+$")]
ModelRunLimit = Annotated[int, Field(ge=0, le=2**63 - 1)]


class SchedulerSettingsError(ValueError):
    """스케줄러 설정을 읽거나 검증할 수 없다."""


class SchedulerSettings(BaseModel):
    """작업을 점유할 때 적용할 스케줄러 설정."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    max_concurrent_tasks: int = Field(default=DEFAULT_MAX_CONCURRENT_TASKS, ge=1, le=2**63 - 1)
    model_max_parallel_runs: dict[ModelId, ModelRunLimit] = Field(default_factory=dict)
    provider_model_max_parallel_runs: dict[ProviderId, dict[ModelId, ModelRunLimit]] = Field(default_factory=dict)

    def nvidia_model_limits(self) -> dict[str, int]:
        """기존 NVIDIA 모델 한도를 유지하고 공급자별 설정을 우선 적용한다."""
        return self.model_max_parallel_runs | self.provider_model_max_parallel_runs.get("nvidia", {})

    def model_limit(self, model: ModelReference) -> int | None:
        if model.provider == "nvidia":
            return self.nvidia_model_limits().get(model.model_id)
        return self.provider_model_max_parallel_runs.get(model.provider, {}).get(model.model_id)


def load_scheduler_settings(path: Path = SCHEDULER_SETTINGS_PATH) -> SchedulerSettings:
    """스케줄러 설정을 읽고, 설정 파일이 없으면 기본값을 반환한다."""
    try:
        with path.open(encoding="utf-8") as config_file:
            data = YAML(typ="safe", pure=True).load(config_file)
    except FileNotFoundError:
        return SchedulerSettings()
    except (OSError, UnicodeError, YAMLError):
        raise SchedulerSettingsError("config/scheduler.yaml을 읽을 수 없습니다.") from None

    try:
        return SchedulerSettings.model_validate(data)
    except ValidationError:
        raise SchedulerSettingsError(
            "config/scheduler.yaml의 전역 한도와 모델별 한도를 확인해 주세요."
        ) from None
