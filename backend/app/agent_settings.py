from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from app.paths import PROJECT_ROOT


AGENT_SETTINGS_PATH = PROJECT_ROOT / "config" / "agents.yaml"
DEFAULT_AGENT_SETTINGS_PATH = PROJECT_ROOT / "config" / "agents.example.yaml"

# createFurnitureLayout에서 생성하는 업무 좌석 ID와 일치해야 한다.
OFFICE_SEAT_IDS = {
    "office-lower-row-1-left",
    "office-lower-row-1-right",
    "office-lower-row-2-left",
    "office-lower-row-2-right",
    "office-lower-row-3-left",
    "office-lower-row-3-right",
    "office-upper-row-1-left",
    "office-upper-row-1-right",
    "office-upper-row-2-left",
    "office-upper-row-2-right",
    "office-upper-top-center",
    "project-room-top-left",
    "project-room-bottom-left",
    "project-room-top-right",
    "project-room-bottom-right",
}


class AgentSettingsError(ValueError):
    """에이전트 설정을 읽거나 검증할 수 없다."""


class AgentSeat(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    seat_id: str
    appearance: int = Field(ge=0, le=11)


class AgentRole(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    role_id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    label: str = Field(pattern=r"\S")
    max_parallel_runs: int = Field(ge=0)
    seats: list[AgentSeat]


class AgentSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    roles: list[AgentRole]

    @model_validator(mode="after")
    def validate_assignments(self) -> "AgentSettings":
        """역할 간 좌석 중복을 막고 역할별 실행 한도를 검증한다."""
        role_ids: set[str] = set()
        seat_ids: set[str] = set()

        for role in self.roles:
            if role.role_id in role_ids:
                raise ValueError(f"중복 역할 ID: {role.role_id}")
            role_ids.add(role.role_id)

            if role.max_parallel_runs > len(role.seats):
                raise ValueError(f"실행 한도가 배정 좌석 수를 초과함: {role.role_id}")

            for seat in role.seats:
                if seat.seat_id not in OFFICE_SEAT_IDS:
                    raise ValueError(f"존재하지 않는 좌석: {seat.seat_id}")
                if seat.seat_id in seat_ids:
                    raise ValueError(f"중복 배정된 좌석: {seat.seat_id}")
                seat_ids.add(seat.seat_id)

        return self


def _read_yaml(path: Path) -> object:
    with path.open(encoding="utf-8") as config_file:
        return YAML(typ="safe", pure=True).load(config_file)


def load_agent_settings(path: Path = AGENT_SETTINGS_PATH) -> AgentSettings:
    """사용자 설정이 있으면 읽고, 파일이 없으면 기본 배치를 사용한다."""
    try:
        try:
            data = _read_yaml(path)
        except FileNotFoundError:
            data = _read_yaml(DEFAULT_AGENT_SETTINGS_PATH)

        return AgentSettings.model_validate(data)
    except (OSError, UnicodeError, YAMLError, ValidationError) as error:
        raise AgentSettingsError("에이전트의 역할과 좌석 설정을 확인해 주세요.") from error
