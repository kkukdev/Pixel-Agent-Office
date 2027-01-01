"""오피스 관리자의 공급자별 루프백 실행기 조회와 등록 설정"""

from typing import Annotated, Literal
from urllib.parse import parse_qs, urlsplit

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query, Response
from pydantic import Field, model_validator

from app.modules.auth.github_auth import require_github_session
from app.modules.runtimes.antigravity_account import AntigravityLoginRequest, AntigravityLoginResponse
from app.modules.runtimes.contracts import ExecutionId, ProfileId, RuntimeContract, SubscriptionKind
from app.modules.runtimes.runner_transport import RunnerRequestError
from app.modules.runtimes.runtime_profiles import (
    LEGACY_RUNNER_ID, RunnerNotAllowed, RuntimeProfileConflict, RuntimeProfileError, RuntimeProfileSettings,
    active_runner_id, load_runtime_profiles, save_runner_binding,
)
from app.modules.runtimes.subscription_client import RunnerAccountStatus, runner_link


runner_settings_router = APIRouter(prefix="/runners", dependencies=[Depends(require_github_session)])
ConnectedRunnerStatus = RunnerAccountStatus | Literal["connection_error"]
RunnerDisplayStatus = ConnectedRunnerStatus | Literal["unregistered", "legacy"]


class RunnerSettings(RuntimeContract):
    """실행기 식별자와 로그인 상태만 포함하는 공급자별 관리 응답"""

    runtime: SubscriptionKind
    candidates: list[ProfileId]
    runner_id: ProfileId | None
    status: RunnerDisplayStatus


class RunnerBindingUpdate(RuntimeContract):
    """운영자 허용 목록의 선택과 편집 시작 시점 참조"""

    runner_id: ProfileId | None
    expected: ProfileId | None


class AntigravityAccountStatus(RuntimeContract):
    """공식 CLI에서 확인한 로그인 상태와 실행기 연결 오류만 공개"""

    status: ConnectedRunnerStatus


class CodexAccountRequest(RuntimeContract):
    """등록 시점의 실행기 ID와 허용된 계정 조작만 수용"""

    runner_id: ProfileId
    action: Literal["status", "start", "cancel", "logout"]
    login_id: ExecutionId | None = None

    @model_validator(mode="after")
    def check_cancellation(self) -> "CodexAccountRequest":
        """사용자가 본 대기 로그인에만 취소 요청 허용"""
        if (self.action == "cancel") != (self.login_id is not None):
            raise ValueError("취소에만 대기 중인 로그인 ID를 지정해 주세요.")
        return self


class CodexAccountResponse(RuntimeContract):
    """원본 App Server 계정·오류 응답 대신 정해진 상태와 공식 승인 링크 제공"""

    state: Literal[
        "login_required", "pending", "authenticated", "plan_unconfirmed", "denied", "cancelled",
        "expired", "unsupported_version", "busy", "failed", "unavailable",
    ]
    login_id: ExecutionId | None = None
    auth_url: Annotated[str, Field(max_length=4096)] | None = None

    @model_validator(mode="after")
    def validate_auth_link(self) -> "CodexAccountResponse":
        """동의 주소를 공식 제공자와 고정 포트의 루프백 콜백으로 제한"""
        if (self.state == "pending") != (self.login_id is not None):
            raise ValueError("대기 중인 로그인 ID를 확인할 수 없습니다.")
        if self.auth_url is not None:
            url = urlsplit(self.auth_url)
            redirects = parse_qs(url.query).get("redirect_uri", [])
            if (
                self.state != "pending"
                or (url.scheme, url.netloc, url.path, url.fragment) != ("https", "auth.openai.com", "/oauth/authorize", "")
                or redirects not in ([f"http://{host}:{port}/auth/callback"]
                                    for host in ("127.0.0.1", "localhost") for port in (1455, 1457))
            ):
                raise ValueError("공식 Codex 동의 주소를 확인할 수 없습니다.")
        return self


def _connected_account_status(
    settings: RuntimeProfileSettings, runtime: SubscriptionKind, runner_id: str,
) -> ConnectedRunnerStatus:
    """등록된 루프백 실행기에서 자신의 공급자와 계정 상태 확인"""
    try:
        return runner_link(settings, runtime, runner_id).account_status(runtime)
    except (ValueError, RunnerRequestError):
        return "connection_error"


def _runner_status(settings: RuntimeProfileSettings, runtime: SubscriptionKind, runner_id: str | None) -> RunnerDisplayStatus:
    """선택 없음을 구분하고 이름 있는 실행기에만 인증된 상태를 질의"""
    if runner_id is None:
        return "unregistered"
    if runner_id == LEGACY_RUNNER_ID:
        # 이전 서버는 포트와 내부 토큰 설정만 확인하여 기존 연결 계약을 유지
        try:
            runner_link(settings, runtime, runner_id)
            return "legacy"
        except (ValueError, RunnerRequestError):
            return "connection_error"
    return _connected_account_status(settings, runtime, runner_id)


@runner_settings_router.get("", summary="공급자별 등록 가능한 실행기와 로그인 상태 조회")
def read_runner_settings() -> list[RunnerSettings]:
    """포트·토큰 등 내부 설정을 제외하고 허용된 실행기 ID와 현재 상태만 반환"""
    try:
        settings = load_runtime_profiles()
    except RuntimeProfileError:
        raise HTTPException(status_code=503, detail="런타임 실행기 설정 파일을 확인해 주세요.") from None
    result = []
    for runtime in ("codex_cli", "antigravity_cli"):
        runner_id = active_runner_id(settings, runtime)
        candidates = sorted(name for name, definition in settings.runners.items() if definition.runtime == runtime)
        result.append(RunnerSettings(runtime=runtime, candidates=candidates, runner_id=runner_id,
                                     status=_runner_status(settings, runtime, runner_id)))
    return result


@runner_settings_router.get("/antigravity/account", summary="등록된 Antigravity의 공식 CLI 로그인 상태 확인")
def read_antigravity_account(
    runner_id: Annotated[ProfileId, Query()], response: Response,
) -> AntigravityAccountStatus:
    """현재 등록과 공급자를 확인하고 기존 상태 계약으로 로그인 여부만 조회"""
    try:
        settings = load_runtime_profiles()
    except RuntimeProfileError:
        raise HTTPException(status_code=503, detail="런타임 실행기 설정 파일을 확인해 주세요.") from None
    runtime = "antigravity_cli"
    current = active_runner_id(settings, runtime)
    if current in (None, LEGACY_RUNNER_ID) or current != runner_id:
        raise HTTPException(status_code=409, detail="현재 등록된 Antigravity 실행기를 다시 확인해 주세요.")

    response.headers["Cache-Control"] = "no-store"
    return AntigravityAccountStatus(status=_connected_account_status(settings, runtime, runner_id))


@runner_settings_router.post("/antigravity/account", response_model_exclude_none=True, summary="등록된 Antigravity의 공식 Google 로그인")
def manage_antigravity_account(
    payload: Annotated[object, Body()], response: Response,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> AntigravityLoginResponse:
    """관리 세션과 현재 실행기를 확인한 뒤 같은 공식 CLI 세션에만 요청 전달"""
    if action != "runtime-antigravity-account":
        raise HTTPException(status_code=403, detail="Antigravity 계정 조작 요청을 확인할 수 없습니다.")
    try:
        request = AntigravityLoginRequest.model_validate(payload)
    except ValueError:
        # 검증 응답에 승인 코드나 잘못 보낸 다른 인증 정보가 포함되지 않도록 정규화
        raise HTTPException(status_code=422, detail="Antigravity 로그인 요청을 확인해 주세요.") from None
    try:
        settings = load_runtime_profiles()
        runtime = "antigravity_cli"
        current = active_runner_id(settings, runtime)
        if current in (None, LEGACY_RUNNER_ID) or current != request.runner_id:
            raise HTTPException(status_code=409, detail="현재 등록된 Antigravity 실행기를 다시 확인해 주세요.")
        runner = runner_link(settings, runtime, request.runner_id)
        runner.account_status(runtime, check_account=False)
        data = request.model_dump(exclude={"runner_id"}, exclude_none=True)
        result = AntigravityLoginResponse.model_validate(runner.post("/internal/runtime/antigravity/account", data, timeout=5))
        if (request.login_id and result.login_id and request.login_id != result.login_id) or (
            result.auth_url is not None and request.action not in ("start", "status")
        ):
            raise ValueError
    except (ValueError, RunnerRequestError, RuntimeProfileError):
        raise HTTPException(status_code=503, detail="등록된 Antigravity 실행기의 공식 로그인을 확인할 수 없습니다.") from None
    response.headers["Cache-Control"] = "no-store"
    return result


@runner_settings_router.post("/codex/account", response_model_exclude_none=True, summary="등록된 Codex의 공식 계정 연결 관리")
def manage_codex_account(
    request: CodexAccountRequest, response: Response,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> CodexAccountResponse:
    """관리 세션의 고정 요청만 현재 등록된 Codex 루프백 실행기에 전달"""
    if action != "runtime-codex-account":
        raise HTTPException(status_code=403, detail="Codex 계정 조작 요청을 확인할 수 없습니다.")
    try:
        settings = load_runtime_profiles()
        current = active_runner_id(settings, "codex_cli")
        if current in (None, LEGACY_RUNNER_ID) or current != request.runner_id:
            raise HTTPException(status_code=409, detail="현재 등록된 Codex 실행기를 다시 확인해 주세요.")
        runner = runner_link(settings, "codex_cli", request.runner_id)
        runner.account_status("codex_cli", check_account=False)
        payload = request.model_dump(exclude={"runner_id"}, exclude_none=True)
        result = CodexAccountResponse.model_validate(runner.post("/internal/runtime/codex/account", payload, timeout=5))
        if (result.auth_url is not None) != (request.action == "start" and result.state == "pending"):
            raise ValueError
    except (ValueError, RunnerRequestError, RuntimeProfileError):
        raise HTTPException(status_code=503, detail="등록된 Codex 실행기의 공식 계정 연결을 확인할 수 없습니다.") from None
    response.headers["Cache-Control"] = "no-store"
    return result


@runner_settings_router.put("/{runtime}", status_code=204, summary="공급자 실행기 등록·변경·해제")
def update_runner_binding(
    runtime: SubscriptionKind, update: RunnerBindingUpdate,
    action: Annotated[str | None, Header(alias="X-Office-Action")] = None,
) -> Response:
    """관리 세션의 허용 실행기 선택만 저장하고 공급자 로그인을 시작하지 않음"""
    if action != "runtime-runner-update":
        raise HTTPException(status_code=403, detail="실행기 설정 변경 요청을 확인할 수 없습니다.")
    try:
        save_runner_binding(runtime, update.runner_id, expected=update.expected)
    except RunnerNotAllowed as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    except RuntimeProfileConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from None
    except RuntimeProfileError:
        raise HTTPException(status_code=503, detail="런타임 실행기 설정을 저장할 수 없습니다.") from None
    return Response(status_code=204)
