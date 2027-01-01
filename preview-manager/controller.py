"""신뢰된 단일 호스트의 Preview 실행 재개·실제 컨테이너 정리 및 상태 보고"""

import argparse
import json
import os
import subprocess
from http.client import HTTPConnection, HTTPSConnection, HTTPException
from pathlib import Path
from re import fullmatch
from tempfile import TemporaryDirectory
from time import sleep, time
from urllib.parse import urlsplit
from uuid import UUID

from launch_preview import docker_build_command
from preview_input import read_approval
from serve_static import BUILD_EXIT_CODES


class ControllerError(RuntimeError):
    """호스트 연결 실패 또는 정규화된 컨테이너 관측 오류"""


class ApiRejected(ControllerError):
    """호스트 API의 거절 상태와 민감 원문을 분리"""

    def __init__(self, status: int) -> None:
        """게이트웨이에서 사용할 상태 코드 보관"""
        self.status = status


class ManagerApi:
    """호스트 전용 자격 증명으로 API의 고정 Preview 작업 채널 호출"""

    def __init__(self, origin: str, token: str) -> None:
        """HTTPS 또는 로컬 HTTP만 사용하고 프록시·리디렉션 경로 제외"""
        url = urlsplit(origin)
        if (not url.hostname or url.username or url.password or url.path not in ("", "/") or url.query or url.fragment
            or (url.scheme != "https" and (url.scheme != "http" or url.hostname not in ("127.0.0.1", "::1")))
            or not fullmatch(r"[A-Za-z0-9_-]{32,128}", token)):
            raise ValueError
        self.host, self.port, self.token = url.hostname, url.port, token
        self.connection = HTTPSConnection if url.scheme == "https" else HTTPConnection

    def post(self, action: str, payload: dict, *, assertion: str | None = None) -> dict | None:
        """크기가 제한된 상태 응답만 읽고 호스트 자격 증명 원문 제외"""
        client = self.connection(self.host, self.port, timeout=5)
        try:
            headers = {
                "Authorization": f"Bearer {self.token}", "Content-Type": "application/json",
            }
            if assertion is not None:
                headers["Cf-Access-Jwt-Assertion"] = assertion
            client.request("POST", f"/api/internal/preview/{action}", json.dumps(payload), headers)
            response = client.getresponse()
            if response.status == 409:  # 중지·TTL이 호스트 상태 확인보다 먼저 확정된 경우 다음 폴에서 재조정
                return None
            if response.status != 200:
                raise ApiRejected(response.status)
            raw = response.read(16385)
            if len(raw) > 16384:
                raise ControllerError
            return json.loads(raw)
        except (OSError, HTTPException, ValueError) as error:
            raise ControllerError from error
        finally:
            client.close()


def docker(*arguments: str) -> str:
    """고정 호스트 인자를 넘기고 Docker 원시 오류나 민감 경로 로깅 방지"""
    try:
        reply = subprocess.run(["docker", *arguments], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               stdin=subprocess.DEVNULL, timeout=20, check=True, encoding="utf-8")
        return reply.stdout.strip()
    except (OSError, subprocess.SubprocessError, UnicodeError) as error:
        raise ControllerError from error


def inspect_run(name: str, run: dict) -> bool | None:
    """정해진 이름의 동일 실행·이미지를 확인한 뒤 실행 여부 반환"""
    names = docker("ps", "-a", "--filter", f"name=^/{name}$", "--format", "{{.Names}}")
    if not names:
        return None
    if names != name:
        raise ControllerError
    template = '{{.Image}} {{index .Config.Labels "org.pixelagent.preview.run"}} {{.State.Running}}'
    values = docker("inspect", "--type", "container", "--format", template, name).split()
    if len(values) != 3 or values[:2] != [run["builder_image_id"], run["run_id"]] or values[2] not in ("true", "false"):
        raise ControllerError
    return values[2] == "true"


def start_container(job: dict, workspaces: Path) -> None:
    """승인 JSON을 임시 읽기 전용 마운트로 전달하고 봉인 작업 외의 경로 제외"""
    run = job["run"]
    with TemporaryDirectory(prefix="pao-preview-approval-") as temporary:
        document = Path(temporary).resolve() / "approval.json"
        document.write_text(json.dumps(job["approval"]), encoding="utf-8")
        document.chmod(0o444)
        approval = read_approval(document)
        identity = approval.identity
        if (identity["task_id"], identity["project_id"], identity["content_sha256"], approval.builder_image_id) != (
            run["task_id"], run["project_id"], run["content_sha256"], run["builder_image_id"],
        ):
            raise ControllerError
        sealed = workspaces / str(identity["project_id"]) / str(identity["task_id"]) / "sealed"
        command = docker_build_command(approval, document, sealed, run_id=run["run_id"], expires_at=run["expires_at"])
        # 분리 실행의 bind mount는 파일 삭제 후에도 같은 inode를 사용하므로 권한 유지
        docker(*command[1:])


def probe_container(name: str) -> dict:
    """컨테이너 내부에 고정 probe만 호출하고 응답 원문은 출력하지 않음"""
    return json.loads(docker("exec", name, "/usr/local/bin/python", "-I", "-B", "-c",
        "import json, sys; sys.path.insert(0, '/app'); from serve_static import probe; print(json.dumps(probe()))"))


def build_failure_reason(name: str) -> str:
    """격리 컨테이너의 고정 종료 코드만 공개 가능한 빌드 원인으로 변환"""
    try:
        exit_code = int(docker("inspect", "--type", "container", "--format", "{{.State.ExitCode}}", name))
    except (ControllerError, ValueError):
        return "container_exit"
    return next((reason for reason, code in BUILD_EXIT_CODES.items() if exit_code == code), "container_exit")


def reconcile(api: ManagerApi, workspaces: Path) -> None:
    """기존 컨테이너를 먼저 대조하여 재시작 중복 실행·중지와 health 전이 처리"""
    job = api.post("claim", {})
    if job is None:
        return
    run = job["run"]
    if str(UUID(run["run_id"])) != run["run_id"]:
        raise ControllerError
    name = f"pao-preview-{run['run_id']}"
    running = inspect_run(name, run)
    status = run["status"]

    def report(outcome: str, digest: str | None = None, *, diagnostic: str | None = None) -> None:
        """실행과 스냅샷·이미지 식별자를 고정한 상태 전이 보고"""
        payload = {"run_id": run["run_id"], "content_sha256": run["content_sha256"],
                   "builder_image_id": run["builder_image_id"], "outcome": outcome, "output_sha256": digest}
        if diagnostic is not None:
            payload["diagnostic"] = diagnostic
        api.post("report", payload)

    if status == "stopping":
        if running is not None:
            docker("rm", "--force", name)
        report("removed")
    elif running is None and status == "building":
        now = time()
        if now >= job["approval"]["expires_at"] or now - run["started_at"] >= 120:
            report("build_failed", diagnostic="input" if now >= job["approval"]["expires_at"] else "build_timeout")
            return
        try:
            start_container(job, workspaces)
        except (OSError, ValueError, ControllerError):
            # 실행 명령이 중간에 끊겨도 동일 이름 컨테이너를 먼저 찾아 중복 시작 방지
            if inspect_run(name, run) is None:
                report("build_failed", diagnostic="container_start")
    elif not running:
        if status == "building":
            report("build_failed", diagnostic=build_failure_reason(name))
        else:
            report("health_failed", diagnostic="container_exit")
    else:
        try:
            observation = probe_container(name)
        except (ControllerError, ValueError):
            observation = {"built": None, "healthy": False}
        result = observation["built"]
        if result is not None and (result["task_id"], result["content_sha256"], result["builder_image_id"]) != (
            run["task_id"], run["content_sha256"], run["builder_image_id"],
        ):
            report("build_failed" if status == "building" else "health_failed", diagnostic="identity")
        elif status == "building" and result is not None:
            report("built", result["output_sha256"])
        elif status == "checking" and result and observation["healthy"] is True:
            report("healthy", result["output_sha256"])
        elif status == "building" and time() - run["started_at"] >= 120:
            report("build_failed", diagnostic="build_timeout")
        elif status == "checking" and time() - run["built_at"] >= 15:
            report("health_failed", diagnostic="http_timeout")
        elif status == "ready" and (not observation["healthy"] or not result or result["output_sha256"] != run["output_sha256"]):
            diagnostic = "identity" if result and result["output_sha256"] != run["output_sha256"] else "http_unavailable"
            report("health_failed", diagnostic=diagnostic)


def main() -> int:
    """동일 운영 호스트에서 컨트롤러 한 프로세스를 유지하며 승인 작업 폴링"""
    parser = argparse.ArgumentParser(description="격리 Preview 호스트 컨트롤러")
    parser.add_argument("--api-origin", required=True)
    parser.add_argument("--workspaces", type=Path, required=True)
    parser.add_argument("--lock", type=Path, required=True)
    args = parser.parse_args()
    if os.name != "posix":
        parser.error("Linux Docker 호스트에서 실행해 주세요.")
    from fcntl import LOCK_EX, LOCK_NB, flock

    with args.lock.open("a+b") as lock:
        flock(lock, LOCK_EX | LOCK_NB)
        api = ManagerApi(args.api_origin, os.environ["PREVIEW_MANAGER_TOKEN"])
        while True:
            try:
                reconcile(api, args.workspaces.resolve(strict=True))
            except (ControllerError, OSError, ValueError, KeyError, TypeError):
                pass  # 다음 폴에서 같은 실행을 다시 대조하며 HTTP·Docker 원문은 기록하지 않음
            sleep(2)


if __name__ == "__main__":
    raise SystemExit(main())
