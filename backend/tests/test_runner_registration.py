"""인증된 실행기 등록·공급자 식별·기존 모델 설정의 루프백 통합 검증"""

import json
import os
import tempfile
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response

from app.modules.auth.github_auth import require_github_session
from app.modules.runtimes import runtime_profiles, runtime_router as runtime_routes
from app.modules.runtimes.contracts import AntigravityModelCatalog
from app.modules.runtimes.runner_transport import RunnerRequestError
from app.modules.runtimes.runtime_router import runtime_router
from app.modules.runtimes.subscription_client import configured_subscription_runner


ACTION = {"X-Office-Action": "runtime-runner-update"}
BASE_URL = "/api/runtime/runners"
AGY = "antigravity_cli"
CODEX = "codex_cli"
AGY_TOKEN = "a" * 32
CODEX_TOKEN = "b" * 32


class RunnerRegistrationTests(unittest.TestCase):
    """임시 YAML과 독립 HTTP 실행기로 관리 API와 라우팅 경계 검증"""

    def setUp(self) -> None:
        """운영자 허용 목록, 관리 세션과 공급자별 모의 실행기 준비"""
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = root / "runtime-profiles.yaml"
        self.enterContext(patch.object(runtime_profiles, "RUNTIME_PROFILES_PATH", self.path))
        self.requests: list[tuple[str, str, str | None, dict]] = []
        self.sessions = {AGY: "login_required", CODEX: "authenticated"}
        agy_port = self._listen(AGY, AGY_TOKEN)
        codex_port = self._listen(CODEX, CODEX_TOKEN)
        self.path.write_text(
            f"""# 보존할 운영자 설정
profiles:
  antigravity-read:
    runtime: antigravity_cli
    antigravity: {{model_id: gemini-helium, effort: low}}
runners:
  agy-local: {{runtime: antigravity_cli, port: {agy_port}}}
  codex-local: {{runtime: codex_cli, port: {codex_port}}}
  codex-spare: {{runtime: codex_cli, port: {codex_port}}}
  agy-wrong: {{runtime: antigravity_cli, port: {codex_port}}}
""", encoding="utf-8",
        )
        self.enterContext(patch.dict(os.environ, {
            "AGENT_SERVER_RUNNER_AGY_LOCAL_TOKEN": AGY_TOKEN,
            "AGENT_SERVER_RUNNER_CODEX_LOCAL_TOKEN": CODEX_TOKEN,
            "AGENT_SERVER_RUNNER_CODEX_SPARE_TOKEN": CODEX_TOKEN,
            "AGENT_SERVER_RUNNER_AGY_WRONG_TOKEN": CODEX_TOKEN,
        }, clear=False))
        os.environ.pop("AGENT_SERVER_RUNTIME_PORT", None)
        os.environ.pop("AGENT_SERVER_RUNTIME_TOKEN", None)
        self.client = self._make_client()

    def _listen(self, runtime: str, token: str) -> int:
        """공급자 호출을 하지 않고 인증된 상태·모델 계약만 응답하는 루프백 fixture 기동"""
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            """설치된 실행기 대신 검증용 내부 요청만 처리"""

            def do_POST(self) -> None:
                """공급자·토큰에 따라 정규화된 실행기 상태 응답"""
                authorization = self.headers.get("Authorization")
                if authorization != f"Bearer {token}":
                    self.send_error(401)
                    return
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fixture.requests.append((runtime, self.path, authorization, body))
                if self.path.endswith("/status"):
                    account = "unknown" if body.get("check_account") is False else fixture.sessions[runtime]
                    result = {"runtime": runtime, "account_status": account}
                elif self.path.endswith("/models") and runtime == AGY:
                    result = {"models": [{"model_id": "gemini-helium", "efforts": ["low", "high"]}]}
                else:
                    result = {"ready": False, "error_code": "authentication"}
                output = json.dumps(result).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(output)))
                self.end_headers()
                self.wfile.write(output)

            def log_message(self, format: str, *args: object) -> None:
                """테스트 HTTP 요청 로그 생략"""

        server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        return server.server_port

    def _make_client(self, *, authorized: bool = True) -> TestClient:
        """새 API 인스턴스에 인증 여부를 지정해 저장된 설정 재조회"""
        app = FastAPI()
        app.include_router(runtime_router)
        if authorized:
            app.dependency_overrides[require_github_session] = lambda: object()
        client = TestClient(app)
        self.addCleanup(client.close)
        return client

    def _put(self, runtime: str, selected: str | None, expected: str | None) -> Response:
        """현재 등록 ID를 포함한 관리 요청 전송"""
        return self.client.put(
            f"{BASE_URL}/{runtime}", headers=ACTION, json={"runner_id": selected, "expected": expected},
        )

    def _read(self, client: TestClient | None = None) -> dict[str, dict]:
        """실행기 목록 응답을 공급자별 색인으로 반환"""
        response = (client or self.client).get(BASE_URL)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn(AGY_TOKEN, response.text)
        self.assertNotIn(CODEX_TOKEN, response.text)
        self.assertNotIn("port", response.text)
        return {item["runtime"]: item for item in response.json()}

    def test_registration_change_removal_and_persistence(self) -> None:
        """미등록·로그인 대기·인증 확인, 공급자별 교체·해제, 동시 편집 충돌과 복원"""
        self.assertEqual(self._read()[AGY]["status"], "unregistered")
        self.assertEqual(self.requests, [])
        self.assertEqual(self._put(AGY, "agy-local", None).status_code, 204)
        self.assertEqual(self._put(CODEX, "codex-local", None).status_code, 204)
        current = self._read(self._make_client())
        self.assertEqual((current[AGY]["runner_id"], current[AGY]["status"]), ("agy-local", "login_required"))
        self.assertEqual((current[CODEX]["runner_id"], current[CODEX]["status"]), ("codex-local", "authenticated"))
        self.assertEqual(self._put(CODEX, "codex-local", None).status_code, 409)
        self.assertEqual(self._put(CODEX, "codex-spare", "codex-local").status_code, 204)
        self.assertEqual(self._read()[CODEX]["runner_id"], "codex-spare")
        self.assertEqual(self._put(AGY, None, "agy-local").status_code, 204)
        self.assertEqual(self._read(self._make_client())[AGY]["status"], "unregistered")
        self.assertIsNone(configured_subscription_runner(AGY))
        self.assertEqual(runtime_profiles.load_runtime_profiles().runner_bindings, {AGY: None, CODEX: "codex-spare"})
        self.assertIn("# 보존할 운영자 설정", self.path.read_text(encoding="utf-8"))

    def test_manager_access_and_wrong_provider_are_blocked(self) -> None:
        """로그인·변경 헤더·허용 ID 확인과 다른 공급자 연결로의 기능 호출 차단"""
        no_session = self._make_client(authorized=False)
        self.assertEqual(no_session.get(BASE_URL).status_code, 401)
        self.assertEqual(no_session.put(f"{BASE_URL}/{AGY}", headers=ACTION, json={"runner_id": "agy-local", "expected": None}).status_code, 401)
        self.assertEqual(self.client.put(f"{BASE_URL}/{AGY}", json={"runner_id": "agy-local", "expected": None}).status_code, 403)
        self.assertEqual(self._put(AGY, "codex-local", None).status_code, 422)
        self.assertEqual(self._put(AGY, "unknown-id", None).status_code, 422)
        malformed = {"runner_id": "agy-local", "expected": None, "port": 8080}
        self.assertEqual(self.client.put(f"{BASE_URL}/{AGY}", headers=ACTION, json=malformed).status_code, 422)
        self.assertEqual(self.requests, [])
        self.assertEqual(self._put(AGY, "agy-wrong", None).status_code, 204)
        self.assertEqual(self._read()[AGY]["status"], "connection_error")
        with self.assertRaisesRegex(RunnerRequestError, "configuration"):
            configured_subscription_runner(AGY)
        self.assertEqual(self.client.get("/api/runtime/antigravity/models").status_code, 503)
        self.assertTrue(all(path == "/internal/runtime/status" for _, path, _, _ in self.requests))

    def test_antigravity_options_use_selected_runner_and_preserve_binding(self) -> None:
        """Antigravity 목록과 모델 저장이 등록된 실행기를 쓰고 등록 설정을 보존"""
        self.assertEqual(self._put(AGY, "agy-local", None).status_code, 204)
        listing = self.client.get("/api/runtime/antigravity/models")
        self.assertEqual(listing.json(), {"models": [{"model_id": "gemini-helium", "efforts": ["low", "high"]}]})
        response = self.client.put(
            "/api/runtime/profiles/antigravity-read/antigravity", headers={"X-Office-Action": "runtime-antigravity-update"},
            json={"expected": {"model_id": "gemini-helium", "effort": "low"},
                  "selection": {"model_id": "gemini-helium", "effort": "high"}},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["antigravity"]["effort"], "high")
        self.assertEqual(runtime_profiles.load_runtime_profiles().runner_bindings, {AGY: "agy-local"})
        self.assertTrue(all(runtime == AGY and token == f"Bearer {AGY_TOKEN}" for runtime, _, token, _ in self.requests))

    def test_runner_change_during_model_validation_does_not_save_options(self) -> None:
        """조회한 계정과 저장 시점의 등록이 다르면 모델 옵션의 덮어쓰기 차단"""
        self.assertEqual(self._put(AGY, "agy-local", None).status_code, 204)
        catalog = runtime_routes._antigravity_catalog

        def changed(settings: runtime_profiles.RuntimeProfileSettings | None) -> AntigravityModelCatalog:
            """현재 카탈로그를 조회한 직후 다른 관리 요청의 등록 해제 재현"""
            approved = catalog(settings)
            runtime_profiles.save_runner_binding(AGY, None, expected="agy-local")
            return approved

        with patch.object(runtime_routes, "_antigravity_catalog", side_effect=changed):
            response = self.client.put(
                "/api/runtime/profiles/antigravity-read/antigravity", headers={"X-Office-Action": "runtime-antigravity-update"},
                json={"expected": {"model_id": "gemini-helium", "effort": "low"},
                      "selection": {"model_id": "gemini-helium", "effort": "high"}},
            )
        self.assertEqual(response.status_code, 409)
        saved = runtime_profiles.load_runtime_profiles()
        self.assertEqual(saved.profiles["antigravity-read"].antigravity.effort, "low")
        self.assertEqual(saved.runner_bindings, {AGY: None})

    def test_legacy_fallback_is_kept_except_for_explicit_registration_and_removal(self) -> None:
        """기존 단일 실행기 호환과 관리 연결 해제 이후 묵시적 폴백 차단"""
        port = runtime_profiles.load_runtime_profiles().runners["codex-local"].port
        with patch.dict(os.environ, {"AGENT_SERVER_RUNTIME_PORT": str(port), "AGENT_SERVER_RUNTIME_TOKEN": CODEX_TOKEN}):
            self.assertEqual(self._read()[AGY]["status"], "legacy")
            runner = configured_subscription_runner(AGY)
            self.assertIsNotNone(runner)
            self.assertEqual(runner.port, port)
            self.assertEqual(self.requests, [])
            self.assertEqual(self._put(AGY, "agy-local", "legacy").status_code, 204)
            self.assertEqual(self._put(AGY, None, "agy-local").status_code, 204)
            self.assertIsNone(configured_subscription_runner(AGY))
            self.assertEqual(self._read()[CODEX]["status"], "legacy")
