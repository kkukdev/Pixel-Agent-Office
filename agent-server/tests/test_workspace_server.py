"""격리 Runner의 봉인본 범위·권한·기동 제한 회귀 검증"""

import json
import unittest
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4
from zipfile import ZipFile

import workspace_server


class WorkspaceRunnerTests(unittest.TestCase):
    """임시 아카이브만 사용한 작업별 요청과 읽기 제한 검증"""

    def setUp(self) -> None:
        """봉인된 합성 자료와 일치하는 읽기 요청 준비"""
        self.directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.archive = self.directory / "files.zip"
        with ZipFile(self.archive, "w") as snapshot:
            snapshot.writestr("workspace.txt", "workspace fixture")
            snapshot.writestr("unrelated.txt", "not returned")
        attempt = {key: str(uuid4()) for key in ("task_id", "run_id", "attempt_id")}
        identity = dict(project_id="project-a", repo_id=11, installation_id=22, content_sha256=sha256(self.archive.read_bytes()).hexdigest())
        manifest = dict(identity, task_id=attempt["task_id"], workspace_id="snapshot-a", base_sha="a" * 40, files=2, created_at=1)
        (self.directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        self.runner = self.enterContext(workspace_server.WorkspaceRunner(("127.0.0.1", 0), "r" * 32, self.directory))
        self.request = {
            "attempt": attempt, "workspace": {"workspace_id": "snapshot-a", "snapshot_sha": "a" * 40},
            "mounted_grant": dict(identity, mode="B"), "profile": {"profile_id": "workspace-check", "runtime": "fixture"},
            "instruction": "poc:workspace-read", "permission_profile": "read-only", "deadline": int(time()) + 30,
        }

    def test_rejects_out_of_scope_before_opening_workspace(self) -> None:
        """미승인·만료·범위 위조 및 쓰기 요청에서 아카이브 접근 방지"""
        cases = (
            ("mounted_grant", "mode", "A"), ("mounted_grant", "repo_id", 33),
            ("mounted_grant", "project_id", "project-b"), ("mounted_grant", "installation_id", 33),
            ("mounted_grant", "content_sha256", "b" * 64), ("mounted_grant", "approved_until", int(time()) + 60),
            ("attempt", "task_id", str(uuid4())), ("workspace", "snapshot_sha", "b" * 40),
            ("profile", "runtime", "codex_cli"), (None, "permission_profile", "workspace-write"),
            (None, "instruction", "poc:remote-write"), (None, "deadline", int(time()) - 1),
        )
        with patch.object(workspace_server, "file_digest", side_effect=AssertionError):
            for section, key, value in cases:
                with self.subTest(key=key, value=value):
                    request = deepcopy(self.request)
                    (request if section is None else request[section])[key] = value
                    with self.assertRaises(ValueError):
                        self.runner.execute(request)
            request = deepcopy(self.request)
            request["mounted_grant"].update(mode="A", approved_until=int(time()) - 1)
            with self.assertRaises(ValueError):
                self.runner.execute(request)
        self.assertFalse(self.runner.used)

    def test_only_one_approved_read(self) -> None:
        """유효 범위의 승인으로 고정 파일만 읽고 동일 실행 재사용 거절"""
        self.request["mounted_grant"].update(mode="A", approved_until=self.request["deadline"])
        self.assertEqual(self.runner.execute(self.request)["summary"], "workspace fixture")
        with self.assertRaises(ValueError):
            self.runner.execute(self.request)

    def test_changed_archive_is_rejected(self) -> None:
        """기동 이후 봉인본 내용이 변경되면 결과 노출 없이 실패 처리"""
        with self.archive.open("ab") as stream:
            stream.write(b"modified")
        result = self.runner.execute(self.request)
        self.assertEqual((result["status"], result["error_code"]), ("failed", "configuration"))
        self.assertNotIn("summary", result)

    def test_rejects_unsafe_linux_isolation(self) -> None:
        """모의 Linux 메타데이터로 잘못된 OS 격리 조건에서 기동 차단 확인"""
        workspace, token = workspace_server.WORKSPACE, workspace_server.TOKEN_FILE
        isolated_mounts = ["/", str(workspace), str(token), "/dev", "/proc", "/sys"]
        for allowed, user, flags, mounts, capabilities, interfaces, secrets in (
            (True, 1000, 1, isolated_mounts, 0, ["lo"], [token.name]),
            (False, 0, 1, isolated_mounts, 0, ["lo"], [token.name]),
            (False, 1000, 0, isolated_mounts, 0, ["lo"], [token.name]),
            (False, 1000, 1, [*isolated_mounts, "/workspace/foreign"], 0, ["lo"], [token.name]),
            (False, 1000, 1, [*isolated_mounts, "/app/data"], 0, ["lo"], [token.name]),
            (False, 1000, 1, [*isolated_mounts, "/dev/host"], 0, ["lo"], [token.name]),
            (False, 1000, 1, isolated_mounts, 1, ["lo"], [token.name]),
            (False, 1000, 1, isolated_mounts, 0, ["lo", "eth0"], [token.name]),
            (False, 1000, 1, isolated_mounts, 0, ["lo"], [token.name, "production-token"]),
        ):
            with self.subTest(user=user, flags=flags, mounts=mounts, capabilities=capabilities, interfaces=interfaces, secrets=secrets):
                info = "\n".join(f"1 0 0:1 / {path} ro" for path in mounts)
                status = f"CapEff:\t{capabilities:016x}\nNoNewPrivs:\t1\n"
                with (
                    patch.object(workspace_server.sys, "platform", "linux"),
                    patch.object(workspace_server.os, "geteuid", return_value=user, create=True),
                    patch.object(workspace_server.os, "statvfs", return_value=SimpleNamespace(f_flag=flags), create=True),
                    patch.object(workspace_server.os, "ST_RDONLY", 1, create=True),
                    patch.object(Path, "read_text", side_effect=[info, status]),
                    patch.object(Path, "iterdir", side_effect=[[Path(name) for name in entries] for entries in (interfaces, secrets)]),
                    patch.object(Path, "exists", return_value=False), patch.object(Path, "is_symlink", return_value=False),
                ):
                    if allowed:
                        workspace_server.require_isolation(workspace, token)
                    else:
                        with self.assertRaises(ValueError):
                            workspace_server.require_isolation(workspace, token)
