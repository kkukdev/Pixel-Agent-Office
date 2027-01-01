"""신뢰된 운영 호스트에서 승인 이미지 ID로만 단건 빌드 컨테이너를 시작"""

import argparse
import subprocess
from pathlib import Path

from preview_input import PreviewApproval, read_approval
from preview_isolation import MEMORY_BYTES, PIDS, SCRATCH_BYTES, SHM_BYTES


def docker_build_command(
    approval: PreviewApproval, approval_file: Path, sealed: Path, *, run_id: str | None = None, expires_at: int | None = None,
) -> list[str]:
    """임의 인자·포트·환경 파일 없이 승인 파일과 단일 봉인 디렉터리만 전달"""
    if not sealed.is_dir() or sealed.is_symlink() or sealed.resolve() != sealed.absolute():
        raise ValueError("작업별 sealed 디렉터리를 지정해 주세요.")
    # Docker mount 인자 구분자와 제어 문자가 있는 호스트 경로 거절
    if any(any(char in str(path) for char in ',"\r\n') for path in (approval_file, sealed)):
        raise ValueError("지원하지 않는 마운트 경로입니다.")
    mode = ["--rm"]
    entry = "import sys; sys.path.insert(0, '/app'); from build_static import main; raise SystemExit(main())"
    if run_id is not None:
        mode = ["--detach", "--name", f"pao-preview-{run_id}", "--label", f"org.pixelagent.preview.run={run_id}",
                "--env", f"PREVIEW_RUN_EXPIRES_AT={expires_at}"]
        entry = "import sys; sys.path.insert(0, '/app'); from serve_static import main; raise SystemExit(main())"
    return [
        "docker", "run", *mode, "--pull=never", "--init", "--user=1000:1000", "--read-only", "--network=none",
        "--cgroupns=private", "--ipc=private", "--no-healthcheck", "--cap-drop=ALL", "--security-opt=no-new-privileges:true", "--cpus=1",
        f"--memory={MEMORY_BYTES}", f"--memory-swap={MEMORY_BYTES}", f"--pids-limit={PIDS}",
        f"--shm-size={SHM_BYTES}", "--ulimit=nofile=128:128", "--ulimit=core=0:0",
        "--log-driver=none",
        "--tmpfs", f"/scratch:rw,nosuid,nodev,noexec,size={SCRATCH_BYTES},uid=1000,gid=1000,mode=0700",
        "--mount", f"type=bind,source={approval_file},target=/approval.json,readonly",
        "--mount", f"type=bind,source={sealed},target=/input,readonly",
        "--env", f"PREVIEW_APPROVED_IMAGE_ID={approval.builder_image_id}",
        "--entrypoint=/usr/local/bin/python", approval.builder_image_id, "-I", "-B", "-c",
        entry,
    ]


def main() -> int:
    """승인 파일·봉인본 경로를 확인하고 추가 다운로드 없이 로컬 이미지 사용"""
    parser = argparse.ArgumentParser(description="승인된 단건 정적 Preview 빌드")
    parser.add_argument("--approval", type=Path, required=True)
    parser.add_argument("--sealed", type=Path, required=True)
    args = parser.parse_args()
    try:
        approval_file, sealed = args.approval.absolute(), args.sealed.absolute()
        approval = read_approval(approval_file)
        command = docker_build_command(approval, approval_file, sealed)
        return subprocess.run(command, check=False).returncode
    except (OSError, ValueError):
        parser.error("승인 파일, 작업별 봉인본 경로 및 Docker 실행 환경을 확인해 주세요.")


if __name__ == "__main__":
    raise SystemExit(main())
