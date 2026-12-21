"""스케줄러 전역 및 공급자·모델별 동시 실행 한도 설정 로드·저장 모듈"""

from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from app.core.paths import PROJECT_ROOT
from app.modules.providers.provider_settings import ModelReference, ProviderId


SCHEDULER_SETTINGS_PATH = PROJECT_ROOT / "config" / "scheduler.yaml"
DEFAULT_MAX_CONCURRENT_TASKS = 2
ModelId = Annotated[str, Field(pattern=r"^\S+$")]
ModelRunLimit = Annotated[int, Field(ge=0, le=2**63 - 1)]
_write_lock = Lock()


class SchedulerSettingsError(ValueError):
    """스케줄러 설정 파일 읽기·검증·저장 실패 예외"""


class SchedulerSettings(BaseModel):
    """작업 점유 시 적용할 전역 및 모델별 동시 실행 한도 설정 모델"""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    max_concurrent_tasks: int = Field(default=DEFAULT_MAX_CONCURRENT_TASKS, ge=1, le=2**63 - 1)
    model_max_parallel_runs: dict[ModelId, ModelRunLimit] = Field(default_factory=dict)
    provider_model_max_parallel_runs: dict[ProviderId, dict[ModelId, ModelRunLimit]] = Field(default_factory=dict)

    def model_limits_for(self, provider_id: str) -> dict[str, int]:
        """지정 공급자의 모델별 동시 실행 한도 사전 반환(NVIDIA는 구버전 설정 병합 우선)"""
        limits = self.provider_model_max_parallel_runs.get(provider_id, {})
        return self.model_max_parallel_runs | limits if provider_id == "nvidia" else limits

    def model_limit(self, model: ModelReference) -> int | None:
        """지정 모델 참조의 동시 실행 한도 조회(미지정 시 None 반환)"""
        return self.model_limits_for(model.provider).get(model.model_id)


def load_scheduler_settings(path: Path | None = None) -> SchedulerSettings:
    """스케줄러 YAML 설정 로드 및 파일 미존재 시 기본 설정 반환"""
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
    """스케줄러 설정 검증 및 동시 읽기 충돌 방지를 위한 임시 파일 원자적 교체 저장"""
    target_path = SCHEDULER_SETTINGS_PATH if path is None else path
    try:
        validated = SchedulerSettings.model_validate(settings.model_dump(mode="python"))
    except ValidationError:
        raise SchedulerSettingsError(
            "config/scheduler.yaml의 전역 한도와 모델별 한도를 확인해 주세요."
        ) from None

    # 직렬화 락과 동일 디렉토리 임시 파일 교체로 워커의 부분 읽기 방지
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
