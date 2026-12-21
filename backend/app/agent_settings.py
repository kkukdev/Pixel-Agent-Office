"""오피스 에이전트 역할·좌석 설정 로드 및 병렬 한도 저장 모듈"""

from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from app.core.paths import PROJECT_ROOT


AGENT_SETTINGS_PATH = PROJECT_ROOT / "config" / "agents.yaml"
DEFAULT_AGENT_SETTINGS_PATH = PROJECT_ROOT / "config" / "agents.example.yaml"
_write_lock = Lock()

# createFurnitureLayout에서 생성하는 업무 좌석 15개 ID와 1:1 일치 필수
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
    """에이전트 설정 파일 로드·검증·저장 실패 예외"""


class AgentRoleNotFoundError(AgentSettingsError):
    """지정한 역할 ID가 오피스 설정에 없을 때 발생하는 예외"""


class AgentRoleLimitError(AgentSettingsError):
    """역할 동시 실행 한도가 허용 범위(0~좌석 수)를 벗어났을 때 발생하는 예외"""


class AgentSeat(BaseModel):
    """오피스 업무 좌석 ID와 캐릭터 외형 번호 설정 모델"""

    model_config = ConfigDict(extra="forbid", strict=True)

    seat_id: str
    appearance: int = Field(ge=0, le=11)


class AgentRole(BaseModel):
    """에이전트 역할 식별자·표시명·병렬 한도·배정 좌석 목록 모델"""

    model_config = ConfigDict(extra="forbid", strict=True)

    role_id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    label: str = Field(pattern=r"\S")
    max_parallel_runs: int = Field(ge=0)
    seats: list[AgentSeat]


class AgentSettings(BaseModel):
    """전체 오피스 역할 배치와 좌석 유일성 검증 모델"""

    model_config = ConfigDict(extra="forbid", strict=True)

    roles: list[AgentRole]

    @model_validator(mode="after")
    def validate_assignments(self) -> "AgentSettings":
        """역할 ID 중복, 좌석 중복, 좌석 수 초과 병렬 한도 일괄 검증

        Returns:
            검증을 통과한 `AgentSettings` 인스턴스

        Raises:
            ValueError: 중복 역할·미등록 좌석·중복 좌석·좌석 수 초과 한도 발견 시 발생
        """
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
    """UTF-8 YAML 파일을 안전 로더로 파싱

    Args:
        path: 읽을 YAML 파일 경로

    Returns:
        파싱된 원시 Python 객체
    """
    with path.open(encoding="utf-8") as config_file:
        return YAML(typ="safe", pure=True).load(config_file)


def load_agent_settings(path: Path | None = None) -> AgentSettings:
    """사용자 에이전트 설정 로드 및 파일 미존재 시 기본 배치 대체

    Args:
        path: 설정 파일 경로. 생략 시 `AGENT_SETTINGS_PATH` 사용

    Returns:
        검증된 `AgentSettings` 객체

    Raises:
        AgentSettingsError: 파일 I/O, YAML 구문, 스키마 검증 실패 시 발생
    """
    target_path = AGENT_SETTINGS_PATH if path is None else path
    try:
        try:
            data = _read_yaml(target_path)
        except FileNotFoundError:
            # 사용자 설정 파일이 없으면 기본 예제 배치를 폴백으로 사용
            data = _read_yaml(DEFAULT_AGENT_SETTINGS_PATH)

        return AgentSettings.model_validate(data)
    except (OSError, UnicodeError, YAMLError, ValidationError) as error:
        raise AgentSettingsError("에이전트의 역할과 좌석 설정을 확인해 주세요.") from error


def save_role_parallel_limit(
    role_id: str,
    max_parallel_runs: int,
    path: Path | None = None,
) -> AgentRole:
    """지정 역할의 동시 실행 한도를 좌석 수 상한 내에서 검증 후 원자적 저장

    Args:
        role_id: 한도를 변경할 역할 ID
        max_parallel_runs: 새 동시 실행 한도(0 이상, 배정 좌석 수 이하)
        path: 저장 대상 YAML 경로. 생략 시 `AGENT_SETTINGS_PATH` 사용

    Returns:
        갱신된 `AgentRole` 객체

    Raises:
        AgentRoleNotFoundError: 지정한 역할 ID가 존재하지 않을 때 발생
        AgentRoleLimitError: 한도가 `0 ~ 좌석 수` 범위를 벗어날 때 발생
        AgentSettingsError: 파일 쓰기 또는 YAML 직렬화 실패 시 발생
    """
    target_path = AGENT_SETTINGS_PATH if path is None else path
    with _write_lock:
        settings = load_agent_settings(target_path)
        target_role = next((role for role in settings.roles if role.role_id == role_id), None)
        if target_role is None:
            raise AgentRoleNotFoundError("오피스에 설정된 역할을 찾을 수 없습니다.")

        seat_count = len(target_role.seats)
        if (
            not isinstance(max_parallel_runs, int)
            or isinstance(max_parallel_runs, bool)
            or max_parallel_runs < 0
            or max_parallel_runs > seat_count
        ):
            raise AgentRoleLimitError(
                f"{target_role.label} 역할의 동시 실행 한도는 0~{seat_count} 범위여야 합니다."
            )

        updated_role = target_role.model_copy(update={"max_parallel_runs": max_parallel_runs})
        updated_settings = AgentSettings.model_validate(
            {
                "roles": [
                    updated_role.model_dump(mode="python")
                    if role.role_id == role_id
                    else role.model_dump(mode="python")
                    for role in settings.roles
                ]
            }
        )

        temporary_path: Path | None = None
        try:
            target_path.parent.mkdir(parents=True, exist_ok=True)
            # 워커가 쓰기 도중의 불완전 파일을 읽지 않도록 동일 디렉토리 임시 파일로 교체
            with NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=target_path.parent,
                delete=False,
            ) as temporary:
                temporary_path = Path(temporary.name)
                YAML(typ="safe", pure=True).dump(updated_settings.model_dump(mode="json"), temporary)
            temporary_path.replace(target_path)
        except (OSError, YAMLError):
            raise AgentSettingsError("에이전트 설정을 저장할 수 없습니다.") from None
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

        return updated_role
