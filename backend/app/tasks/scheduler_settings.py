from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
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
_write_lock = Lock()


class SchedulerSettingsError(ValueError):
    """스케줄러 설정을 읽거나 검증할 수 없다."""


class SchedulerSettings(BaseModel):
    """작업을 점유할 때 적용할 스케줄러 설정."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    max_concurrent_tasks: int = Field(default=DEFAULT_MAX_CONCURRENT_TASKS, ge=1, le=2**63 - 1)
    model_max_parallel_runs: dict[ModelId, ModelRunLimit] = Field(default_factory=dict)
    provider_model_max_parallel_runs: dict[ProviderId, dict[ModelId, ModelRunLimit]] = Field(default_factory=dict)

    def model_limits_for(self, provider_id: str) -> dict[str, int]:
        """NVIDIA의 기존 설정을 읽고 공급자별 설정이 있으면 해당 값을 우선 적용한다."""
        limits = self.provider_model_max_parallel_runs.get(provider_id, {})
        return self.model_max_parallel_runs | limits if provider_id == "nvidia" else limits

    def model_limit(self, model: ModelReference) -> int | None:
        return self.model_limits_for(model.provider).get(model.model_id)


def load_scheduler_settings(path: Path | None = None) -> SchedulerSettings:
    """스케줄러 설정을 읽고, 설정 파일이 없으면 기본값을 반환한다."""
    target_path = SCHEDULER_SETTINGS_PATH if path is None else path
    try:
        with target_path.open(encoding="utf-8") as config_file:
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


def save_scheduler_settings(
    settings: SchedulerSettings,
    path: Path | None = None,
) -> None:
    """스케줄러 설정을 검증하고 워커가 쓰기 도중 파일을 읽지 않도록 원자적으로 교체한다."""
    target_path = SCHEDULER_SETTINGS_PATH if path is None else path
    try:
        validated = SchedulerSettings.model_validate(settings.model_dump(mode="python"))
    except ValidationError:
        raise SchedulerSettingsError(
            "config/scheduler.yaml의 전역 한도와 모델별 한도를 확인해 주세요."
        ) from None

    with _write_lock:
        temporary_path: Path | None = None
        try:
            target_path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=target_path.parent,
                delete=False,
            ) as temporary:
                temporary_path = Path(temporary.name)
                YAML(typ="safe", pure=True).dump(validated.model_dump(mode="json"), temporary)
            temporary_path.replace(target_path)
        except (OSError, YAMLError):
            raise SchedulerSettingsError("스케줄러 설정을 저장할 수 없습니다.") from None
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
