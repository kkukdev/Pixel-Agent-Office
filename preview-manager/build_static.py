"""고정 Vite 정적 프로필을 제한된 일회성 프로세스로 실행"""

import json
import os
import signal
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time
from zipfile import BadZipFile

from preview_input import PROFILE, InvalidPreviewInput, read_approval, stage_snapshot
from preview_isolation import IsolationError, require_isolation


NODE = Path("/usr/local/bin/node")
VITE = Path("/opt/preview-toolchain/node_modules/vite/bin/vite.js")
RECIPE = Path(__file__).with_name("vite-static.config.mjs")
BUILD_SECONDS = 90
OUTPUT_BYTES = 16 * 1024 * 1024
OUTPUT_FILES = 512


class BuildError(RuntimeError):
    """원시 빌드 로그 없이 외부로 반환할 정규화 빌드 오류"""


def run_vite(source: Path, output: Path, scratch: Path, *, node: Path = NODE, vite: Path = VITE) -> None:
    """저장소 설정·쉘·운영 환경 변수 없이 이미지의 고정 Vite만 시간 제한 실행"""
    command = [str(node), str(vite), "build", str(source), "--config", str(RECIPE), "--configLoader", "native", "--outDir", str(output),
               "--emptyOutDir", "--logLevel", "silent"]
    env = {"PATH": str(node.parent) + os.pathsep + os.defpath, "HOME": str(scratch), "TMPDIR": str(scratch), "CI": "1"}
    if os.name == "nt":  # Docker 없는 합성 입력 검증에서 Windows 프로세스 실행에 필요한 OS 변수
        env["SystemRoot"] = os.environ["SystemRoot"]
        env["TEMP"] = str(scratch)
    with subprocess.Popen(command, env=env, cwd=scratch, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, start_new_session=os.name != "nt") as child:
        try:
            exit_code = child.wait(timeout=BUILD_SECONDS)
        except subprocess.TimeoutExpired:
            if os.name == "nt":
                child.kill()
            else:
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            child.wait()
            raise BuildError("timeout") from None
    if exit_code != 0:
        raise BuildError("build_failed")


def summarize_output(output: Path) -> dict[str, int | str]:
    """산출물 개수·합계·일반 파일을 제한하고 파일 목록과 내용의 체크섬만 반환"""
    if not (output / "index.html").is_file() or output.is_symlink():
        raise BuildError("invalid_output")
    digest = sha256()
    size = count = 0
    for path in sorted(output.rglob("*")):
        if path.is_symlink() or path.resolve() != path.absolute():
            raise BuildError("invalid_output")
        if path.is_dir():
            continue
        if not path.is_file():
            raise BuildError("invalid_output")
        count += 1
        size += path.stat().st_size
        if count > OUTPUT_FILES or size > OUTPUT_BYTES:
            raise BuildError("output_limit")
        digest.update(path.relative_to(output).as_posix().encode("utf-8") + b"\0")
        digest.update(sha256(path.read_bytes()).digest())
    return {"output_sha256": digest.hexdigest(), "output_bytes": size, "output_files": count}


@contextmanager
def prepared_build(approval_file: Path, sealed: Path, scratch: Path, image_id: str) -> Iterator[tuple[Path, dict]]:
    """검증된 정적 산출물을 사용 동안만 임시 경로에 유지"""
    try:
        require_isolation()
    except (OSError, ValueError):
        raise IsolationError from None
    approval = read_approval(approval_file)
    if approval.builder_image_id != image_id:
        raise InvalidPreviewInput
    with TemporaryDirectory(prefix="preview-", dir=scratch) as temp:
        working = Path(temp)
        source, output = working / "source", working / "dist"
        source.mkdir()
        stage_snapshot(sealed, source, approval)
        if time() >= approval.expires_at:
            raise InvalidPreviewInput
        run_vite(source, output, working)
        yield output, {
            "status": "built", "profile": PROFILE, "task_id": approval.identity["task_id"],
            "content_sha256": approval.identity["content_sha256"], "builder_image_id": approval.builder_image_id,
            **summarize_output(output),
        }


def build_approved(approval_file: Path, sealed: Path, scratch: Path, image_id: str) -> dict:
    """단건 검증 빌드 결과를 반환하고 산출물 임시 경로 회수"""
    with prepared_build(approval_file, sealed, scratch, image_id) as (_, result):
        return result


def main() -> int:
    """봉인본·승인의 고정 마운트만 사용하고 원문 없는 단일 JSON 결과 출력"""
    try:
        result = build_approved(Path("/approval.json"), Path("/input"), Path("/scratch"), os.getenv("PREVIEW_APPROVED_IMAGE_ID", ""))
    except IsolationError:
        result = {"status": "failed", "error": "isolation_required"}
    except BuildError as error:
        result = {"status": "failed", "error": str(error)}
    except (OSError, ValueError, BadZipFile, RuntimeError):
        result = {"status": "failed", "error": "invalid_input_or_environment"}
    print(json.dumps(result))
    return 0 if result["status"] == "built" else 1


if __name__ == "__main__":
    raise SystemExit(main())
