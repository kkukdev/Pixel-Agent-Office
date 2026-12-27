"""오피스 관리자의 공급자별 루프백 실행기 조회와 등록 설정"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Response

from app.modules.auth.github_auth import require_github_session
from app.modules.runtimes.contracts import ProfileId, RuntimeContract, SubscriptionKind
from app.modules.runtimes.runner_transport import RunnerRequestError
from app.modules.runtimes.runtime_profiles import (
    LEGACY_RUNNER_ID, RunnerNotAllowed, RuntimeProfileConflict, RuntimeProfileError, RuntimeProfileSettings,
    active_runner_id, load_runtime_profiles, save_runner_binding,
)
from app.modules.runtimes.subscription_client import runner_link


runner_settings_router = APIRouter(prefix="/runners", dependencies=[Depends(require_github_session)])
RunnerDisplayStatus = Literal["unregistered", "legacy", "connection_error", "login_required", "authenticated", "unknown"]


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


def _runner_status(settings: RuntimeProfileSettings, runtime: SubscriptionKind, runner_id: str | None) -> RunnerDisplayStatus:
    """선택 없음을 구분하고 이름 있는 실행기에만 인증된 상태를 질의"""
    if runner_id is None:
        return "unregistered"
    try:
        link = runner_link(settings, runtime, runner_id)
        # 이전 서버에 새 상태 엔드포인트를 요구하지 않고 프로필 준비 조회는 그대로 사용
        return "legacy" if runner_id == LEGACY_RUNNER_ID else link.account_status(runtime)
    except (ValueError, RunnerRequestError):
        return "connection_error"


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
