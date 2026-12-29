"""Preview 호스트 인자·격리 검증·봉인 입력과 Docker 없는 합성 Vite 빌드 검증"""

import os
import subprocess
import sys
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from test_workspace_checkout import archive

from app.modules.previews.approval import issue_preview_approval
from app.modules.workspaces import checkout_archive, workspace_store


ROOT = Path(__file__).resolve().parents[2]
IMAGE_ID = "sha256:" + "d" * 64


class PreviewBuildTests(TestCase):
    """운영 DB·자격 증명·Docker 없이 임시 입력에서 검증하는 단건 빌더"""

    @classmethod
    def setUpClass(cls) -> None:
        """독립 이미지의 순수-Python 모듈을 테스트에서 로딩"""
        with patch.object(sys, "path", [str(ROOT / "preview-manager"), *sys.path]):
            cls.builder = import_module("build_static")
            cls.launcher = import_module("launch_preview")
            cls.inputs = import_module("preview_input")
            cls.isolation = import_module("preview_isolation")

    def setUp(self) -> None:
        """현행 저장소가 생성한 합성 봉인본과 관리 API 승인 형식 준비"""
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(workspace_store, "WORKSPACE_ROOT", self.root / "snapshots"))
        self.enterContext(patch.dict(sys.modules, {"checkout_archive": checkout_archive}))
        owner = workspace_store.WorkspaceOwner(project_id="demo", task_id=str(uuid4()), repo_id=7, installation_id=8,
                                              workspace_id="fixed", base_sha="b" * 40)
        data = archive({"root/index.html": '<link rel="stylesheet" href="./style.css"><p>approved fixture</p>',
                        "root/style.css": "p { color: navy; }", "root/vite.config.mjs": 'throw new Error("unexpected config")',
                        "root/postcss.config.mjs": 'throw new Error("unexpected postcss config")',
                        "root/config/provider.env": "synthetic credential"})
        self.snapshot = workspace_store.prepare_workspace_snapshot(owner, lambda: data)
        self.sealed = self.root / "snapshots" / owner.project_id / owner.task_id / "sealed"
        self.approval = self.root / "approval.json"
        self.approval.write_text(issue_preview_approval(self.snapshot, IMAGE_ID).model_dump_json(), encoding="utf-8")

    def test_launcher_enforces_resources_and_only_two_read_only_mounts(self) -> None:
        """승인 이미지로만 실행하고 소켓·운영 데이터·네트워크 전달 경로 제외"""
        approval = self.inputs.read_approval(self.approval)
        args = self.launcher.docker_build_command(approval, self.approval, self.sealed)
        self.assertTrue({"--pull=never", "--network=none", "--read-only", "--user=1000:1000", "--pids-limit=32",
                         "--cpus=1", "--memory=536870912", "--memory-swap=536870912", "--cap-drop=ALL", IMAGE_ID} <= set(args))
        mounts = [args[index + 1] for index, value in enumerate(args) if value == "--mount"]
        self.assertEqual(len(mounts), 2)
        self.assertTrue(all(mount.endswith(",readonly") for mount in mounts))
        self.assertNotIn("docker.sock", " ".join(args))
        self.assertIn("noexec", args[args.index("--tmpfs") + 1])
        self.assertEqual(args[args.index("--env") + 1], f"PREVIEW_APPROVED_IMAGE_ID={IMAGE_ID}")

    def test_stage_rejects_wrong_sha_image_and_expired_approval(self) -> None:
        """민감 경로 제외, 고정 봉인 ZIP 검증 및 만료·이미지 불일치 시 빌드 금지"""
        approval = self.inputs.read_approval(self.approval)
        target = self.root / "source"
        target.mkdir()
        self.inputs.stage_snapshot(self.sealed, target, approval)
        self.assertTrue((target / "index.html").is_file())
        self.assertFalse((target / "config" / "provider.env").exists())
        with patch.object(self.inputs, "time", return_value=approval.expires_at), self.assertRaises(self.inputs.InvalidPreviewInput):
            self.inputs.read_approval(self.approval)
        with (patch.object(self.builder, "require_isolation"), patch.object(self.builder, "run_vite") as run,
              self.assertRaises(self.inputs.InvalidPreviewInput)):
            self.builder.build_approved(self.approval, self.sealed, self.root, "sha256:" + "e" * 64)
        run.assert_not_called()
        payload = self.sealed / "files.zip"
        payload.chmod(0o600)
        payload.write_bytes(b"modified")
        with self.assertRaises(self.inputs.InvalidPreviewInput):
            self.inputs.stage_snapshot(self.sealed, target, approval)

    def test_os_checks_reject_host_mount_and_missing_resource_limit(self) -> None:
        """Linux 마운트 메타데이터와 실제 형식의 모의 cgroup 제한 검사"""
        directory = self.root / "cgroup"
        directory.mkdir()
        for name, value in {"cpu.max": "100000 100000", "memory.max": "536870912", "memory.swap.max": "0", "pids.max": "32"}.items():
            (directory / name).write_text(value, encoding="ascii")
        self.isolation._check_cgroup(directory)
        (directory / "pids.max").write_text("max", encoding="ascii")
        with self.assertRaises(self.isolation.IsolationError):
            self.isolation._check_cgroup(directory)
        safe = "\n".join(f"1 0 0:1 / {path} {mode} - {kind} none {mode}" for path, mode, kind in (
            ("/", "ro", "overlay"), ("/input", "ro", "ext4"), ("/approval.json", "ro", "ext4"),
            ("/scratch", "rw,nosuid,nodev,noexec", "tmpfs"), ("/dev/shm", "rw,nosuid,nodev,noexec", "tmpfs"),
            ("/sbin/docker-init", "ro", "ext4"),
        ))
        with (patch.object(Path, "exists", return_value=False), patch.object(os, "ST_RDONLY", 1, create=True),
              patch.object(os, "statvfs", return_value=SimpleNamespace(f_flag=1, f_blocks=100, f_frsize=4096), create=True)):
            self.isolation._check_mounts(safe)
            with self.assertRaises(self.isolation.IsolationError):
                self.isolation._check_mounts(safe + "\n2 0 0:1 / /input/foreign rw - ext4 none rw")

    def test_os_check_rejects_network_and_elevated_identity(self) -> None:
        """외부 인터페이스나 권한이 있는 경우 마운트 검사 전에 빌드 거절"""
        clean = "CapEff:\t0000000000000000\nCapPrm:\t0000000000000000\nCapBnd:\t0000000000000000\nNoNewPrivs:\t1\n"
        for user, status, interfaces in (
            (0, clean, ["lo"]), (1000, clean, ["lo", "eth0"]),
            (1000, clean.replace("0000000000000000", "0000000000000001"), ["lo"]),
            (1000, clean.replace("NoNewPrivs:\t1", "NoNewPrivs:\t0"), ["lo"]),
        ):
            with (self.subTest(user=user, status=status, interfaces=interfaces),
                  patch.object(sys, "platform", "linux"), patch.object(os, "geteuid", return_value=user, create=True),
                  patch.object(os, "getegid", return_value=1000, create=True), patch.object(os, "getgroups", return_value=[], create=True),
                  patch.object(Path, "read_text", return_value=status),
                  patch.object(Path, "iterdir", return_value=iter(map(Path, interfaces))),
                  patch.object(self.isolation, "_check_mounts") as mounts,
                  self.assertRaises(self.isolation.IsolationError)):
                self.isolation.require_isolation()
            mounts.assert_not_called()

    def test_build_excludes_host_credentials_and_enforces_timeout(self) -> None:
        """고정 Vite에 허용 환경만 전달하고 제한 초과 시 실행 프로세스 회수"""
        with (patch.dict(os.environ, {"PROVIDER_API_KEY": "synthetic", "NODE_OPTIONS": "synthetic"}),
              patch.object(subprocess, "Popen") as popen, patch.object(self.builder.os, "killpg", create=True) as stop_group):
            child = popen.return_value.__enter__.return_value
            child.wait.side_effect = [subprocess.TimeoutExpired("vite", self.builder.BUILD_SECONDS), 0]
            with self.assertRaisesRegex(self.builder.BuildError, "timeout"):
                self.builder.run_vite(self.root / "source", self.root / "dist", self.root)
            env = popen.call_args.kwargs["env"]
            self.assertNotIn("PROVIDER_API_KEY", env)
            self.assertNotIn("NODE_OPTIONS", env)
            self.assertEqual(popen.call_args.kwargs["stderr"], subprocess.DEVNULL)
            child.wait.assert_any_call(timeout=90)
            if os.name == "nt":
                child.kill.assert_called_once_with()
            else:
                stop_group.assert_called_once()

    def test_approved_fixture_builds_with_installed_vite(self) -> None:
        """기존 Node와 Vite로 합성 파일만 빌드하고 고정 recipe·산출물 검증"""
        node = os.getenv("PREVIEW_TEST_NODE")
        vite = ROOT / "frontend" / "node_modules" / "vite" / "bin" / "vite.js"
        if not node or not Path(node).is_file() or not vite.is_file():
            self.skipTest("이미 설치된 PREVIEW_TEST_NODE와 frontend Vite가 필요합니다.")
        real_run = self.builder.run_vite

        def build_fixture(source: Path, output: Path, scratch: Path) -> None:
            """파일 내용과 빌드 성공을 기존 도구로 검증하고 패키지 설치 생략"""
            real_run(source, output, scratch, node=Path(node), vite=vite)
            self.assertIn("approved fixture", (output / "index.html").read_text(encoding="utf-8"))

        with (patch.object(self.builder, "require_isolation"), patch.object(self.builder, "run_vite", side_effect=build_fixture)):
            result = self.builder.build_approved(self.approval, self.sealed, self.root, IMAGE_ID)
        self.assertEqual((result["status"], result["content_sha256"]), ("built", self.snapshot.content_sha256))
        self.assertGreaterEqual(result["output_files"], 2)
        self.assertRegex(result["output_sha256"], r"^[a-f0-9]{64}$")
