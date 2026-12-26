"""Codex 읽기 전용 실행 정책, 결과 정규화 및 프로세스 종료 회귀 검사"""

import json
import os
import signal
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from threading import Event, Timer
from time import monotonic, sleep
from unittest.mock import Mock, patch

from adapters import codex


def fixture_events(answer: str) -> bytes:
    """고정 샘플에 대한 비대화형 Codex 완료 이벤트 구성"""
    return "\n".join(json.dumps(event) for event in (
        {"type": "thread.started", "thread_id": "private-session"},
        {"type": "turn.started"},
        {"type": "item.completed", "item": {"type": "command_execution", "aggregated_output": "private-tool-output"}},
        {"type": "item.completed", "item": {"type": "agent_message", "text": json.dumps({"text": answer})}},
        {"type": "turn.completed"},
    )).encode("utf-8")


class CodexFixtureTests(unittest.TestCase):
    """승인·버전·공식 계정 로그인과 JSONL 검증의 호출 순서 검사"""

    def setUp(self) -> None:
        """모의 마운트와 CLI 출력으로 검증하며 공급자 통신 차단"""
        self.expected = "고정 샘플"
        self.cancelled = Event()
        self.scratch = self.enterContext(tempfile.TemporaryDirectory())
        make_scratch = tempfile.TemporaryDirectory
        self.enterContext(patch.object(codex, "TemporaryDirectory", side_effect=lambda **_: make_scratch(dir=self.scratch)))
        self.isolation = self.enterContext(patch.object(codex, "_read_approved_fixture", return_value=self.expected))
        self.invoke = self.enterContext(patch.object(codex, "_invoke"))

    def test_confirmed_chatgpt_runs_the_fixed_read_only_command(self) -> None:
        """고정 버전·계정 확인 후 샌드박스와 답변 스키마가 지정된 요청 한 건 실행"""
        self.invoke.side_effect = [
            (0, b"codex-cli 0.180.0\n"),
            (0, b"Logged in using ChatGPT\n"),
            (0, b""),
            (0, fixture_events(self.expected)),
        ]
        result = codex.run_fixture(subscription_confirmed=True, cancelled=self.cancelled)

        self.assertEqual(result, codex.CodexResult("completed", events=("thread_started", "started", "completed")))
        self.assertEqual(self.invoke.call_count, 4)
        command = self.invoke.call_args.args[0]
        for flag in ("--json", "--ephemeral", "--ignore-user-config", "--ignore-rules", "--output-schema"):
            self.assertIn(flag, command)
        profile = tomllib.loads(codex.PROFILE_FLAGS[-1])["permissions"]["poc-read"]
        self.assertEqual(profile["filesystem"]["/workspace"], "read")
        self.assertEqual(profile["filesystem"]["/codex-home"], "deny")
        self.assertFalse(profile["network"]["enabled"])
        self.assertIn(codex.PROFILE_FLAGS[-1], command)
        self.assertIn(codex.PROFILE_FLAGS[-1], self.invoke.call_args_list[2].args[0])
        self.assertEqual(command[command.index("--ask-for-approval") + 1], "never")
        self.assertIn('forced_login_method="chatgpt"', command)
        self.assertNotIn(self.expected, command[-1])
        self.assertNotIn("private-", str(result))

    def test_confirmation_and_isolation_are_required_before_invocation(self) -> None:
        """수동 구독 확인과 작업 공간 격리 조건 확인 전 CLI 호출 거절"""
        result = codex.run_fixture(subscription_confirmed=False, cancelled=self.cancelled)
        self.assertEqual(result.reason, "subscription_confirmation_required")
        self.isolation.assert_not_called()

        self.isolation.side_effect = codex.CodexRunError("blocked", "read_only_mount_required")
        result = codex.run_fixture(subscription_confirmed=True, cancelled=self.cancelled)
        self.assertEqual(result.reason, "read_only_mount_required")
        self.invoke.assert_not_called()

    def test_unapproved_version_and_api_login_do_not_start_model(self) -> None:
        """알파 버전·API 키 로그인에서 모델 요청 전 차단"""
        self.invoke.return_value = (0, b"codex-cli 0.180.0-alpha.5.1\n")
        self.assertEqual(codex.run_fixture(subscription_confirmed=True, cancelled=self.cancelled).reason,
                         "unsupported_cli_version")
        self.invoke.assert_called_once()

        self.invoke.reset_mock()
        self.invoke.side_effect = [(0, b"codex-cli 0.180.0\n"), (0, b"Logged in using an API key\n")]
        self.assertEqual(codex.run_fixture(subscription_confirmed=True, cancelled=self.cancelled).reason,
                         "chatgpt_login_required")
        self.assertEqual(self.invoke.call_count, 2)

    def test_failed_sandbox_check_does_not_start_model(self) -> None:
        """샘플·인증 파일 권한 검사에서 오류가 나면 모델 요청 차단"""
        self.invoke.side_effect = [(0, b"codex-cli 0.180.0\n"), (0, b"Logged in using ChatGPT\n"), (1, b"")]
        result = codex.run_fixture(subscription_confirmed=True, cancelled=self.cancelled)
        self.assertEqual(result, codex.CodexResult("blocked", "sandbox_check_failed"))
        self.assertEqual(self.invoke.call_count, 3)


class CodexOutputTests(unittest.TestCase):
    """원시 응답 비노출 및 종료 코드·샘플 결과 동시 검증"""

    def test_quota_error_drops_the_provider_message(self) -> None:
        """구독 소진 사유로 변환하고 공급자 원문을 응답에서 제외"""
        data = b'{"type":"turn.failed","error":{"message":"You hit your usage limit. private-message"}}'
        self.assertEqual(codex._normalize(data, 1, "expected"),
                         codex.CodexResult("blocked", "subscription_limit", ("failed",)))

    def test_incomplete_malformed_and_mismatched_results_fail(self) -> None:
        """종료 성공만으로 샘플 읽기를 완료 처리하지 않음"""
        for data, code, reason in (
            (b'{"type":"turn.started"}', 0, "fixture_not_confirmed"),
            (b"{", 0, "invalid_events"),
            (fixture_events("other"), 0, "fixture_not_confirmed"),
            (fixture_events("expected"), 1, "cli_error"),
        ):
            with self.subTest(reason=reason):
                self.assertEqual(codex._normalize(data, code, "expected").reason, reason)


class CodexProcessTests(unittest.TestCase):
    """제한 시간과 취소가 새 프로세스 그룹의 종료를 요청하는지 검사"""

    def test_process_group_receives_term_and_kill(self) -> None:
        """정상 종료 유예 후 같은 그룹에 남은 프로세스 정리"""
        process = Mock(pid=701)
        process.wait.side_effect = [subprocess.TimeoutExpired("codex", 1), 0]
        with patch.object(os, "killpg", create=True) as kill, patch.object(signal, "SIGKILL", 9, create=True):
            codex._stop_group(process)
        self.assertEqual([call.args for call in kill.call_args_list], [(701, signal.SIGTERM), (701, 9)])
        self.assertEqual(process.wait.call_count, 2)

    def test_cancel_and_deadline_do_not_inherit_environment(self) -> None:
        """취소·시간 초과 정리와 API 키 환경 상속 차단"""
        with tempfile.TemporaryDirectory() as scratch:
            for stop in ("cancelled", "timed_out"):
                cancelled = Event()
                process = Mock()
                process.poll.return_value = None
                with (
                    self.subTest(stop=stop),
                    patch.dict(os.environ, {"OPENAI_API_KEY": "private-key", "GITHUB_TOKEN": "private-token"}),
                    patch.object(codex.subprocess, "Popen", return_value=process) as spawn,
                    patch.object(codex, "_stop_group") as cleanup,
                    patch.object(codex, "monotonic", side_effect=(0.0, 2.0)),
                ):
                    if stop == "cancelled":
                        def request_cancel(*args, **kwargs):
                            """모의 프로세스 생성 직후 사용자 취소 전달"""
                            cancelled.set()
                            return process

                        spawn.side_effect = request_cancel
                    with self.assertRaises(codex.CodexRunError) as error:
                        codex._invoke(("exec",), Path(scratch), 1.0, cancelled)
                    self.assertEqual(error.exception.result.status, stop)
                    cleanup.assert_called_once_with(process)
                    self.assertTrue(spawn.call_args.kwargs["start_new_session"])
                    self.assertEqual(set(spawn.call_args.kwargs["env"]),
                                     {"CODEX_HOME", "HOME", "TMPDIR", "PATH", "LANG"})

    @unittest.skipUnless(sys.platform == "linux", "Linux에서 실제 프로세스 그룹 종료 검증")
    def test_linux_timeout_and_cancel_stop_real_descendants(self) -> None:
        """모의 CLI와 그 자식 프로세스가 취소·만료 후 파일을 쓰지 못하는지 확인"""
        parent = (
            "import subprocess, sys, time; "
            "subprocess.Popen([sys.executable, '-c', sys.argv[1], sys.argv[2], sys.argv[3]]); time.sleep(30)"
        )
        child = (
            "import pathlib, sys, time; pathlib.Path(sys.argv[1]).touch(); "
            "time.sleep(2); pathlib.Path(sys.argv[2]).touch()"
        )
        with tempfile.TemporaryDirectory() as scratch:
            for expected in ("cancelled", "timed_out"):
                marker = Path(scratch) / expected
                ready = Path(scratch) / f"{expected}-ready"
                cancelled = Event()
                timeout = 5.0 if expected == "cancelled" else 1.0
                timer = Timer(1.0, cancelled.set) if expected == "cancelled" else None
                if timer is not None:
                    timer.start()
                try:
                    with (
                        self.subTest(expected=expected),
                        patch.object(codex, "CODEX_BINARY", Path(sys.executable)),
                        patch.object(codex, "FIXTURE_FILE", Path(scratch) / "workspace.txt"),
                        self.assertRaises(codex.CodexRunError) as error,
                    ):
                        codex._invoke(
                            ("-c", parent, child, str(ready), str(marker)), Path(scratch), monotonic() + timeout, cancelled,
                        )
                    self.assertEqual(error.exception.result.status, expected)
                    self.assertTrue(ready.exists())
                finally:
                    if timer is not None:
                        timer.cancel()
                        timer.join()
            sleep(2.1)
            self.assertEqual({path.name for path in Path(scratch).iterdir()}, {"cancelled-ready", "timed_out-ready"})
