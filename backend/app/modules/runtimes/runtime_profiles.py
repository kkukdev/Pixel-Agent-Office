"""역할별 API 모델과 런타임 프로필 조회 및 구독 CLI 설정 저장"""

from copy import deepcopy
from os import getenv
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import Annotated, Literal

from pydantic import Field, ValidationError, model_validator
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap
from ruamel.yaml.error import YAMLError

from app.core.paths import PROJECT_ROOT
from app.modules.providers.provider_settings import RoleModels, resolve_role_models
from app.modules.runtimes.contracts import (
    AntigravityOptions, CodexOptions, ProfileId, RuntimeCapability, RuntimeCommandChoice, RuntimeContract, RuntimeProfile,
    RuntimeSelection, RuntimeWorkspace, SubscriptionKind,
)


RUNTIME_PROFILES_PATH = PROJECT_ROOT / "config" / "runtime-profiles.yaml"
DEFAULT_API_PROFILE = "existing-api"
LEGACY_RUNNER_ID = "legacy"
COMPOSE_RUNNER_ENDPOINTS: dict[SubscriptionKind, tuple[str, int]] = {
    "codex_cli": ("pao-codex-internal", 8081),
    "antigravity_cli": ("pao-antigravity-internal", 8080),
}
_write_lock = Lock()


class RuntimeProfileError(ValueError):
    """런타임 프로필 설정 조회 또는 검증 실패"""


class RuntimeProfileConflict(RuntimeProfileError):
    """기존 선택이나 파일이 편집 중 변경된 경우"""


class SubscriptionProfileNotFound(LookupError):
    """요청 공급자에 수정할 기존 CLI 프로필이 없는 경우"""


class RunnerNotAllowed(LookupError):
    """요청한 실행기가 해당 공급자의 운영자 허용 목록에 없는 경우"""


class ApiRuntimeProfile(RuntimeProfile):
    """기존 공급자 설정과 동일한 역할별 주·예비 모델 참조"""

    runtime: Literal["api"] = "api"
    models: RoleModels


class RuntimeProfileDefinition(RuntimeContract):
    """YAML의 런타임 종류와 공급자 옵션 선언, 실행기 인증정보 제외"""

    runtime: Literal["api", "codex_cli", "antigravity_cli", "fixture"]
    antigravity: AntigravityOptions | None = None
    codex: CodexOptions | None = None

    @model_validator(mode="after")
    def check_runtime_options(self) -> "RuntimeProfileDefinition":
        """런타임과 모델 옵션이 일치하는 선언만 허용"""
        if self.antigravity is not None and self.runtime != "antigravity_cli":
            raise ValueError("Antigravity 모델은 Antigravity CLI 프로필에만 지정할 수 있습니다.")
        if self.codex is not None and self.runtime != "codex_cli":
            raise ValueError("Codex 모델은 Codex CLI 프로필에만 지정할 수 있습니다.")
        return self


class ProjectRuntimeRules(RuntimeContract):
    """허용 프로필, 기능별 첫 선택과 프로젝트에 고정된 읽기 전용 스냅샷"""

    allowed_profiles: Annotated[list[ProfileId], Field(min_length=1)]
    automatic: dict[RuntimeCapability, ProfileId] = Field(default_factory=dict)
    workspace: RuntimeWorkspace | None = None
    # 같은 workspace_id의 이전 봉인본 읽기만 허용하며 실행·checkout 승인에는 미사용
    workspace_read_history: Annotated[list[Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]], Field(max_length=32)] = Field(default_factory=list)


class RuntimeRunnerDefinition(RuntimeContract):
    """운영자가 준비한 공급자별 루프백 또는 Compose 내부 주소 선언"""

    runtime: SubscriptionKind
    port: Annotated[int, Field(ge=1, le=65535)]
    host: Literal["127.0.0.1", "pao-codex-internal", "pao-antigravity-internal"] = "127.0.0.1"

    @model_validator(mode="after")
    def check_compose_endpoint(self) -> "RuntimeRunnerDefinition":
        """운영 Compose에서는 공급자별 내부 DNS와 고정 포트만 선택 허용"""
        if self.host != "127.0.0.1" and (self.host, self.port) != COMPOSE_RUNNER_ENDPOINTS[self.runtime]:
            raise ValueError("공급자에 지정된 내부 실행기 주소를 확인해 주세요.")
        return self


class RuntimeProfileSettings(RuntimeContract):
    """작업 프로필, 프로젝트 규칙, 운영자 실행기 목록 및 공급자별 등록 상태"""

    profiles: dict[ProfileId, RuntimeProfileDefinition] = Field(default_factory=dict)
    projects: dict[ProfileId, ProjectRuntimeRules] = Field(default_factory=dict)
    runners: dict[ProfileId, RuntimeRunnerDefinition] = Field(default_factory=dict)
    runner_bindings: dict[SubscriptionKind, ProfileId | None] = Field(default_factory=dict)


def load_runtime_profiles() -> RuntimeProfileSettings:
    """독립 프로필 YAML을 읽고 미설정이면 빈 정의를 반환"""
    try:
        with RUNTIME_PROFILES_PATH.open(encoding="utf-8") as stream:
            return _validate_runtime_profiles(YAML(typ="safe", pure=True).load(stream))
    except FileNotFoundError:
        return RuntimeProfileSettings()
    except (OSError, UnicodeError, YAMLError, ValidationError):
        raise RuntimeProfileError("config/runtime-profiles.yaml의 런타임 프로필을 확인해 주세요.") from None


def _validate_runtime_profiles(raw: object) -> RuntimeProfileSettings:
    """로드와 저장에 적용하는 프로필 스키마와 예약 ID 검증"""
    settings = RuntimeProfileSettings.model_validate(raw)
    if DEFAULT_API_PROFILE in settings.profiles:
        raise RuntimeProfileError(f"{DEFAULT_API_PROFILE}은 기존 API 프로필의 예약 이름입니다.")
    if any((key == "workspace-check") != (profile.runtime == "fixture") for key, profile in settings.profiles.items()):
        raise RuntimeProfileError("fixture 런타임은 workspace-check 검증 프로필에만 지정할 수 있습니다.")
    if LEGACY_RUNNER_ID in settings.runners or LEGACY_RUNNER_ID in settings.runner_bindings.values():
        raise RuntimeProfileError("legacy는 기존 단일 실행기의 예약 이름입니다.")
    return settings


def active_runner_id(settings: RuntimeProfileSettings, runtime: SubscriptionKind) -> str | None:
    """공급자별 선택과 명시적 해제를 우선하고 기존 단일 연결은 설정된 경우에만 반환"""
    if runtime in settings.runner_bindings:
        return settings.runner_bindings[runtime]
    if getenv("AGENT_SERVER_RUNTIME_PORT") is not None or getenv("AGENT_SERVER_RUNTIME_TOKEN") is not None:
        return LEGACY_RUNNER_ID
    return None


def _write_runtime_profiles(document: CommentedMap, parser: YAML, source: str) -> None:
    """변경 대상 외 YAML을 보존하고 전체 파일과 동시 편집을 검증한 뒤 교체"""
    _validate_runtime_profiles(document)
    temporary_path = None
    try:
        # 워커가 중간 상태를 읽지 않도록 같은 디렉터리에 기록 후 원자적으로 교체
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=RUNTIME_PROFILES_PATH.parent, delete=False) as temporary:
            temporary_path = Path(temporary.name)
            parser.dump(document, temporary)
        temporary_path.chmod(RUNTIME_PROFILES_PATH.stat().st_mode & 0o777)
        if RUNTIME_PROFILES_PATH.read_text(encoding="utf-8") != source:
            raise RuntimeProfileConflict("런타임 설정 파일이 변경됐습니다. 상태를 새로고침해 주세요.")
        temporary_path.replace(RUNTIME_PROFILES_PATH)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def save_runner_binding(runtime: SubscriptionKind, runner_id: str | None, *, expected: str | None) -> None:
    """현재 연결을 비교한 뒤 허용 실행기 선택 또는 명시적 해제만 저장"""
    with _write_lock:
        parser = YAML(typ="rt")
        parser.preserve_quotes = True
        try:
            source = RUNTIME_PROFILES_PATH.read_text(encoding="utf-8")
            document = parser.load(source)
            settings = _validate_runtime_profiles(document)
            current = active_runner_id(settings, runtime)
            if current != expected:
                raise RuntimeProfileConflict("실행기 등록 상태가 변경됐습니다. 상태를 새로고침해 주세요.")
            if runner_id is not None:
                runner = settings.runners.get(runner_id)
                if runner is None or runner.runtime != runtime:
                    raise RunnerNotAllowed("이 공급자에 허용된 실행기를 선택해 주세요.")
            if current == runner_id:
                return
            # null 해제 표시는 재시작 후 기존 단일 실행기로의 자동 재연결도 차단
            bindings = deepcopy(document.get("runner_bindings", CommentedMap()))
            bindings.yaml_set_anchor(None)
            bindings[runtime] = runner_id
            document["runner_bindings"] = bindings
            _write_runtime_profiles(document, parser, source)
        except FileNotFoundError:
            raise RunnerNotAllowed("운영자가 지정한 실행기 설정 파일이 필요합니다.") from None
        except (OSError, UnicodeError, YAMLError, ValidationError):
            raise RuntimeProfileError("런타임 실행기 설정을 저장할 수 없습니다.") from None


def require_subscription_profile(
    settings: RuntimeProfileSettings, profile_id: str, runtime: SubscriptionKind,
) -> RuntimeProfileDefinition:
    """런타임 설정에서 요청 공급자의 편집 가능한 기존 선언 조회"""
    profile = settings.profiles.get(profile_id)
    if profile is None or profile.runtime != runtime:
        provider = "Codex" if runtime == "codex_cli" else "Antigravity"
        raise SubscriptionProfileNotFound(f"설정할 {provider} 프로필을 찾을 수 없습니다.")
    return profile


def save_subscription_options(
    profile_id: str, runtime: SubscriptionKind, options: AntigravityOptions | CodexOptions, *,
    expected: AntigravityOptions | CodexOptions | None, checked_settings: RuntimeProfileSettings,
) -> None:
    """동시 편집을 검사하고 선택 프로필만 갱신한 YAML을 원자적으로 교체"""
    key = "codex" if runtime == "codex_cli" else "antigravity"
    provider = "Codex" if runtime == "codex_cli" else "Antigravity"
    checked_runner = active_runner_id(checked_settings, runtime)
    with _write_lock:
        parser = YAML(typ="rt")
        parser.preserve_quotes = True
        try:
            try:
                source = RUNTIME_PROFILES_PATH.read_text(encoding="utf-8")
            except FileNotFoundError:
                raise SubscriptionProfileNotFound(f"설정할 {provider} 프로필을 찾을 수 없습니다.") from None
            document = parser.load(source)
            settings = _validate_runtime_profiles(document)
            previous = require_subscription_profile(settings, profile_id, runtime)
            if active_runner_id(settings, runtime) != checked_runner or (
                checked_runner is not None and settings.runners.get(checked_runner) != checked_settings.runners.get(checked_runner)
            ):
                raise RuntimeProfileConflict(f"검증 중 {provider} 실행기가 변경됐습니다. 모델 목록을 다시 확인해 주세요.")
            stored = previous.codex if runtime == "codex_cli" else previous.antigravity
            if stored != expected:
                raise RuntimeProfileConflict("다른 곳에서 프로필이 수정됐습니다. 상태를 새로고침해 주세요.")
            if stored == options:
                return

            # YAML 앵커를 공유하는 다른 프로필이나 주석을 보존하면서 이 선언만 교체
            profile = deepcopy(document["profiles"][profile_id])
            profile.yaml_set_anchor(None)
            node = profile.get(key)
            if node is None:
                profile[key] = options.model_dump(mode="json", exclude_none=True)
            else:
                node.yaml_set_anchor(None)
                node["model_id"] = options.model_id
                if "effort" in node or options.effort is not None:
                    node["effort"] = options.effort
            document["profiles"][profile_id] = profile
            _write_runtime_profiles(document, parser, source)
        except (OSError, UnicodeError, YAMLError, ValidationError):
            raise RuntimeProfileError("런타임 프로필을 저장할 수 없습니다.") from None


def resolve_runtime_profile(
    role_id: str, *, profile_id: str = DEFAULT_API_PROFILE, model_override: str | None = None,
    settings: RuntimeProfileSettings | None = None,
) -> RuntimeProfile:
    """기본 API는 기존 YAML 해석을 재사용하고 지정된 프로필만 독립 설정에서 조회"""
    if profile_id == DEFAULT_API_PROFILE:
        return ApiRuntimeProfile(profile_id=profile_id, models=resolve_role_models(role_id, model_override))

    definitions = settings if settings is not None else load_runtime_profiles()
    definition = definitions.profiles.get(profile_id)
    if definition is None:
        raise RuntimeProfileError("지정한 런타임 프로필을 찾을 수 없습니다.")
    if definition.runtime == "api":
        return ApiRuntimeProfile(profile_id=profile_id, models=resolve_role_models(role_id, model_override))
    if model_override is not None:
        raise RuntimeProfileError("기존 API 모델 오버라이드는 CLI 프로필에 적용할 수 없습니다.")
    return RuntimeProfile(profile_id=profile_id, runtime=definition.runtime, antigravity=definition.antigravity)


def select_runtime_profile(
    role_id: str, *, project_id: str | None, capability: RuntimeCapability, selection: RuntimeSelection,
    settings: RuntimeProfileSettings | None = None,
) -> tuple[RuntimeProfile, RuntimeWorkspace | None]:
    """명시적 지정이나 프로젝트 규칙을 적용하고 허용된 기능과 스냅샷만 전달"""
    if selection.mode == "legacy" or (project_id is None and selection.profile_id == DEFAULT_API_PROFILE):
        if capability != "text":
            raise RuntimeProfileError("기존 API 프로필은 텍스트 작업에만 사용할 수 있습니다.")
        return resolve_runtime_profile(role_id), None

    settings = settings if settings is not None else load_runtime_profiles()
    rules = settings.projects.get(project_id) if project_id is not None else None
    if rules is None:
        raise RuntimeProfileError("프로젝트에 승인된 런타임 규칙을 찾을 수 없습니다.")
    profile_id = selection.profile_id if selection.mode == "manual" else rules.automatic.get(capability)
    if profile_id is None or profile_id not in rules.allowed_profiles:
        raise RuntimeProfileError("이 작업에 사용할 수 있는 프로젝트 런타임 프로필이 없습니다.")
    profile = resolve_runtime_profile(role_id, profile_id=profile_id, settings=settings)
    if profile.capability != capability:
        raise RuntimeProfileError("지정한 프로필이 작업에 필요한 기능을 지원하지 않습니다.")
    if capability == "workspace_read" and rules.workspace is None:
        raise RuntimeProfileError("프로젝트에 승인된 읽기 전용 스냅샷을 지정해 주세요.")
    return profile, rules.workspace if capability == "workspace_read" else None


def require_project_snapshot(settings: RuntimeProfileSettings, project_id: str) -> RuntimeWorkspace:
    """프로젝트 정책에서 승인된 읽기 전용 스냅샷 참조 조회"""
    rules = settings.projects.get(project_id)
    if rules is None or rules.workspace is None:
        raise RuntimeProfileError("프로젝트에 승인된 읽기 전용 스냅샷을 지정해 주세요.")
    return rules.workspace


def pin_runtime_choice(
    role_id: str, *, project_id: str | None, capability: RuntimeCapability, selection: RuntimeSelection,
    settings: RuntimeProfileSettings | None = None,
) -> RuntimeCommandChoice:
    """정책으로 해석한 실행 선택을 재검증용 내부 계약으로 고정"""
    if settings is None and project_id is not None:
        settings = load_runtime_profiles()
    profile, workspace = select_runtime_profile(
        role_id, project_id=project_id, capability=capability, selection=selection, settings=settings,
    )
    choice = RuntimeCommandChoice(
        selection=selection, profile=RuntimeProfile(
            profile_id=profile.profile_id, runtime=profile.runtime, antigravity=profile.antigravity,
        ),
        project_id=project_id, workspace=workspace,
    )
    if settings is not None and profile.runtime in ("codex_cli", "antigravity_cli"):
        return choice.model_copy(update={"runner_id": active_runner_id(settings, profile.runtime)})
    return choice
