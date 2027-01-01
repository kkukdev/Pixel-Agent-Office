"""Preview 호스트 인자·격리 검증·봉인 입력과 Docker 없는 합성 Vite 빌드 검증"""

import os
import subprocess
import sys
from functools import partial
from http.client import HTTPConnection
from importlib import import_module
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import time
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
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
            cls.controller = import_module("controller")
            cls.server = import_module("serve_static")
            cls.gateway = import_module("gateway")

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
        run_id = str(uuid4())
        detached = self.launcher.docker_build_command(
            approval, self.approval, self.sealed, run_id=run_id, expires_at=int(time()) + 900,
        )
        self.assertIn("--detach", detached)
        self.assertNotIn("--rm", detached)
        self.assertNotIn("--publish", detached)
        self.assertIn(f"org.pixelagent.preview.run={run_id}", detached)

    def test_controller_recovers_observations_and_confirms_cleanup(self) -> None:
        """재시작 뒤 동일 컨테이너를 채택하고 실제 정리 명령 성공 뒤에만 슬롯 반환"""
        run = {"run_id": str(uuid4()), "content_sha256": self.snapshot.content_sha256, "builder_image_id": IMAGE_ID,
               "task_id": self.snapshot.task_id, "started_at": int(time()), "status": "building"}
        result = {**run, "output_sha256": "e" * 64}
        api = Mock()
        api.post.return_value = {"run": run}
        controller = self.controller
        with (patch.object(controller, "inspect_run", return_value=True),
              patch.object(controller, "probe_container", return_value={"built": result, "healthy": True}),
              patch.object(controller, "start_container") as start,
              patch.object(controller, "docker") as docker):
            controller.reconcile(api, self.root)
            self.assertEqual(api.post.call_args.args[1]["outcome"], "built")
            run.update(status="checking", built_at=int(time()))
            controller.reconcile(api, self.root)
            self.assertEqual(api.post.call_args.args[1]["outcome"], "healthy")
            result["builder_image_id"] = "sha256:" + "f" * 64
            controller.reconcile(api, self.root)
            self.assertEqual(api.post.call_args.args[1]["outcome"], "health_failed")
            self.assertEqual(api.post.call_args.args[1]["diagnostic"], "identity")
            start.assert_not_called()

            run["status"] = "stopping"
            docker.side_effect = controller.ControllerError
            with self.assertRaises(controller.ControllerError):
                controller.reconcile(api, self.root)
            self.assertEqual(api.post.call_args.args[0], "claim")
            docker.side_effect = None
            controller.reconcile(api, self.root)
            docker.assert_called_with("rm", "--force", f"pao-preview-{run['run_id']}")
            self.assertEqual(api.post.call_args.args[1]["outcome"], "removed")

    def test_builder_failure_codes_are_reported_without_exception_text(self) -> None:
        """분리 실행의 허용 종료 코드로만 빌드 실패 원인 보고"""
        preview, controller = self.server, self.controller
        with (patch.dict(os.environ, {"PREVIEW_RUN_EXPIRES_AT": str(int(time()) + 60), "PREVIEW_APPROVED_IMAGE_ID": IMAGE_ID}),
              patch.object(preview, "prepared_build", side_effect=preview.BuildError("fixture-sensitive-value"))):
            exit_code = preview.main()
        self.assertEqual(exit_code, preview.BUILD_EXIT_CODES["vite"])
        run = {"run_id": str(uuid4()), "task_id": self.snapshot.task_id, "content_sha256": self.snapshot.content_sha256,
               "builder_image_id": IMAGE_ID, "status": "building"}
        api = Mock()
        api.post.return_value = {"run": run}
        with (patch.object(controller, "inspect_run", return_value=False), patch.object(controller, "docker", return_value=str(exit_code))):
            controller.reconcile(api, self.root)
        self.assertEqual(api.post.call_args.args[1]["diagnostic"], "vite")
        self.assertNotIn("fixture-sensitive-value", str(api.post.call_args))

    def test_static_probe_separates_build_result_from_http_health(self) -> None:
        """로컬 루프백 HEAD로 빌드 증거와 정적 인덱스 준비 상태를 개별 확인"""
        marker = self.root / "result.json"
        marker.write_text('{"output_sha256": "fixture"}', encoding="utf-8")
        preview = self.server
        output = self.root / "dist"
        output.mkdir()
        with preview.PreviewHttpServer(("127.0.0.1", 0), partial(preview.StaticPreview, directory=str(output))) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with (patch.object(preview, "PORT", server.server_port), patch.object(preview, "RESULT", marker)):
                    self.assertEqual(preview.probe(), {"built": {"output_sha256": "fixture"}, "healthy": False})
                    (output / "index.html").write_text("<p>ready</p>", encoding="utf-8")
                    self.assertEqual(preview.probe(), {"built": {"output_sha256": "fixture"}, "healthy": True})
            finally:
                server.shutdown()
                thread.join()

    def test_gateway_requires_access_for_documents_and_assets(self) -> None:
        """실제 루프백 경계에서 인증 확인과 정적 응답·쿠키 제외 검증"""
        gateway = self.gateway
        api = Mock()
        run = str(uuid4())
        host = f"{run}.preview.example.net"
        api.post.return_value = {"run_id": run, "expires_at": int(time()) + 30}
        handler = partial(gateway.PreviewGateway, api=api)
        with (gateway.PreviewHttpServer(("127.0.0.1", 0), handler) as server,
              patch.object(gateway, "read_asset", return_value=("text/html", 8, b"<p>1</p>")) as relay):
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()

            def request(method: str, path: str, token: str | None = None) -> tuple[int, dict, bytes]:
                """테스트 전용 호스트와 합성 인증 헤더로 로컬 HTTP 호출"""
                client = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
                headers = {"Host": host, "Cookie": "office_github_session=fixture"}
                if token:
                    headers["Cf-Access-Jwt-Assertion"] = token
                try:
                    client.request(method, path, headers=headers)
                    reply = client.getresponse()
                    return reply.status, dict(reply.getheaders()), reply.read()
                finally:
                    client.close()

            try:
                self.assertEqual(request("GET", "/")[0], 401)
                self.assertEqual(request("GET", "/assets/a.js")[0], 401)
                self.assertEqual(request("GET", "/a/%2e%2e/b", "test.token.fixture")[0], 404)
                api.post.assert_not_called()
                relay.assert_not_called()
                status, headers, body = request("GET", "/", "test.token.fixture")
                self.assertEqual((status, body), (200, b"<p>1</p>"))
                self.assertIn("no-store", headers["Cache-Control"])
                self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
                self.assertNotIn("Set-Cookie", headers)
                api.post.assert_called_once_with("access", {"run_id": run, "host": host}, assertion="test.token.fixture")
                self.assertEqual(request("HEAD", "/assets/a.js", "test.token.fixture")[2], b"")
                self.assertEqual(relay.call_args.args[1:], ("HEAD", "/assets/a.js"))
                api.post.side_effect = gateway.ApiRejected(403)
                self.assertEqual(request("GET", "/", "test.token.fixture")[0], 403)
            finally:
                server.shutdown()
                thread.join()

    def test_asset_relay_reads_only_matching_output(self) -> None:
        """고정 산출물 증거가 일치할 때만 내부 서버의 바이트 반환"""
        preview = self.server
        output = self.root / "relay"
        output.mkdir()
        index = b"<p>preview</p>"
        (output / "index.html").write_bytes(index)
        marker = self.root / "result.json"
        marker.write_text(
            '{"task_id":"fixture","content_sha256":"snapshot","builder_image_id":"image","output_sha256":"output"}',
            encoding="utf-8",
        )
        with preview.PreviewHttpServer(("127.0.0.1", 0), partial(preview.StaticPreview, directory=str(output))) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with (patch.object(preview, "PORT", server.server_port), patch.object(preview, "RESULT", marker),
                      patch.object(preview, "stdout", SimpleNamespace(buffer=BytesIO()))):
                    self.assertEqual(preview.relay_asset("GET", "/", "fixture", "snapshot", "image", "wrong"), 1)
                    self.assertEqual(preview.stdout.buffer.getvalue(), b"")
                    self.assertEqual(preview.relay_asset("GET", "/", "fixture", "snapshot", "image", "output"), 0)
                    self.assertEqual(preview.stdout.buffer.getvalue().partition(b"\n")[2], index)
            finally:
                server.shutdown()
                thread.join()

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
