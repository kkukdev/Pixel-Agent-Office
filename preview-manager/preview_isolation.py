"""실제 Linux 빌드의 네트워크·마운트·프로세스·자원 경계 검증"""

import os
import re
import sys
from pathlib import Path


MEMORY_BYTES = 512 * 1024 * 1024
SCRATCH_BYTES = 96 * 1024 * 1024
SHM_BYTES = 8 * 1024 * 1024
PIDS = 32
SYSTEM_MOUNTS = {
    "/", "/etc/hosts", "/etc/hostname", "/etc/resolv.conf", "/proc", "/sys", "/sys/fs/cgroup",
    "/dev", "/dev/pts", "/dev/mqueue", "/dev/shm", "/proc/bus", "/proc/fs", "/proc/irq", "/proc/sys",
    "/proc/sysrq-trigger", "/proc/acpi", "/proc/interrupts", "/proc/kcore", "/proc/keys",
    "/proc/latency_stats", "/proc/sched_debug", "/proc/timer_list", "/proc/scsi", "/sys/firmware",
    "/sys/devices/virtual/powercap", "/sbin/docker-init",
}


class IsolationError(RuntimeError):
    """OS 격리가 확인되지 않아 빌드 실행 진입을 거절한 상태"""


def require_isolation() -> None:
    """비루트·루프백 전용·읽기 전용 입력·cgroup v2 제한을 모두 확인"""
    if sys.platform != "linux" or os.geteuid() != 1000 or os.getegid() != 1000 or set(os.getgroups()) - {1000}:
        raise IsolationError
    status = Path("/proc/self/status").read_text(encoding="utf-8")
    if any(not re.search(rf"^{name}:[ \t]+0+$", status, re.M) for name in ("CapEff", "CapPrm", "CapBnd")) or not re.search(
        r"^NoNewPrivs:[ \t]+1$", status, re.M,
    ):
        raise IsolationError
    if {entry.name for entry in Path("/sys/class/net").iterdir()} != {"lo"}:
        raise IsolationError
    _check_mounts(Path("/proc/self/mountinfo").read_text(encoding="utf-8"))
    _check_cgroup(Path("/sys/fs/cgroup"))


def _check_mounts(raw: str) -> None:
    """허용한 단일 입력·승인 파일과 제한된 tmpfs만 마운트 가능한지 검증"""
    mounts = {}
    inputs = {"/input", "/approval.json"}
    for line in raw.splitlines():
        left, right = line.split(" - ", 1)
        fields = left.split()
        path, options = fields[4], set(fields[5].split(","))
        if path in mounts or path not in SYSTEM_MOUNTS | inputs | {"/scratch"}:
            raise IsolationError
        mounts[path] = (options, right.split()[0])
    # Docker의 init 실행 파일만 추가 호스트 시스템 마운트로 허용
    read_only = inputs | {"/"} | ({"/sbin/docker-init"} & mounts.keys())
    for path in read_only:
        if path not in mounts or "ro" not in mounts[path][0] or not os.statvfs(path).f_flag & os.ST_RDONLY:
            raise IsolationError
    for path, maximum in (("/scratch", SCRATCH_BYTES), ("/dev/shm", SHM_BYTES)):
        mount = mounts.get(path)
        if mount is None or mount[1] != "tmpfs" or not {"rw", "noexec", "nosuid", "nodev"} <= mount[0]:
            raise IsolationError
        volume = os.statvfs(path)
        if not 0 < volume.f_blocks * volume.f_frsize <= maximum:
            raise IsolationError
    if any(Path(path).exists() for path in ("/run/secrets", "/run/docker.sock", "/var/run/docker.sock", "/app/data", "/codex-home", "/agy-home")):
        raise IsolationError


def _check_cgroup(directory: Path) -> None:
    """컨테이너가 직접 적용받는 CPU·메모리·스왑·PID 상한 확인"""
    quota, period = (directory / "cpu.max").read_text(encoding="ascii").split()
    for name, maximum in (("memory.max", MEMORY_BYTES), ("memory.swap.max", 0), ("pids.max", PIDS)):
        value = (directory / name).read_text(encoding="ascii").strip()
        if not value.isdecimal() or not 0 <= int(value) <= maximum or (maximum > 0 and int(value) == 0):
            raise IsolationError
    if not quota.isdecimal() or not period.isdecimal() or not 0 < int(quota) <= int(period):
        raise IsolationError
