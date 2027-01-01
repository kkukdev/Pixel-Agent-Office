"""임시 DB와 루프백을 사용하는 실행기 등록·공급자 식별·모델 설정 통합 검증"""

import json
import os
import tempfile
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch
from uuid import uuid4

from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import create_engine, event

from app.core import database
from app.modules.auth.github_auth import require_github_session
from app.modules.runtimes import runtime_profiles, runtime_router as runtime_routes
from app.modules.runtimes.contracts import AntigravityModelCatalog, CodexModelCatalog
from app.modules.runtimes.fixture_client import FixtureRunnerClient
from app.modules.runtimes.runner_transport import RunnerRequestError
from app.modules.runtimes.runtime_router import runtime_router
from app.modules.runtimes.subscription_client import configured_subscription_runner, runner_link
from app.modules.runtimes.workspace_runner_client import WorkspaceRunnerClient


ACTION = {"X-Office-Action": "runtime-runner-update"}
BASE_URL = "/api/runtime/runners"
AGY = "antigravity_cli"
CODEX = "codex_cli"
AGY_TOKEN = "a" * 32
CODEX_TOKEN = "b" * 32


class RunnerRegistrationTests(unittest.TestCase):
    """임시 DB·YAML과 독립 HTTP 실행기로 관리 API와 라우팅 경계 검증"""

    def setUp(self) -> None:
        """사용량 이력용 임시 DB와 공급자별 모의 실행기 준비"""
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        url = f"sqlite:///{(root / 'runtime.sqlite3').as_posix()}"
        config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        config.set_main_option("sqlalchemy.url", url)
        command.upgrade(config, "head")
        engine = create_engine(url, connect_args={"autocommit": False})
        event.listen(engine, "connect", database.enable_foreign_keys)
        self.addCleanup(engine.dispose)
        # 프로필 저장 응답의 준비 상태 조회도 테스트 DB에서 사용량 이력을 확인
        self.enterContext(patch.object(database, "engine", engine))
        self.path = root / "runtime-profiles.yaml"
        self.enterContext(patch.object(runtime_profiles, "RUNTIME_PROFILES_PATH", self.path))
        self.requests: list[tuple[str, str, str | None, dict]] = []
        self.sessions = {AGY: "login_required", CODEX: "authenticated"}
        self.codex_account: dict = {"state": "login_required"}
        self.agy_account: dict = {"state": "failed"}
        self.codex_models: dict = {"models": [{"model_id": "codex-test", "efforts": ["minimal", "high"]}]}
        agy_port = self._listen(AGY, AGY_TOKEN)
        codex_port = self._listen(CODEX, CODEX_TOKEN)
        self.path.write_text(
            f"""# 보존할 운영자 설정
profiles:
  codex-read:
    runtime: codex_cli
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
                elif self.path.endswith("/models") and runtime == CODEX:
                    result = fixture.codex_models
                elif self.path.endswith("/codex/account") and runtime == CODEX:
                    result = fixture.codex_account
                elif self.path.endswith("/antigravity/account") and runtime == AGY:
                    result = fixture.agy_account
                elif self.path.endswith("/readiness") and runtime == CODEX:
                    result = {"ready": False, "error_code": "credits_not_blocked"}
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

    def test_antigravity_account_check_reads_only_current_runner_login_status(self) -> None:
        """등록된 실행기의 미인증·로그인·로그아웃·미확인 상태를 캐시 없이 조회"""
        path = f"{BASE_URL}/antigravity/account"
        params = {"runner_id": "agy-local"}
        self.assertEqual(self._make_client(authorized=False).get(path, params=params).status_code, 401)
        self.assertEqual(self.client.get(path, params=params).status_code, 409)
        self.assertEqual(self._put(AGY, "agy-local", None).status_code, 204)
        self.assertEqual(self.client.get(path, params={"runner_id": "codex-local"}).status_code, 409)
        self.assertEqual(self.client.get(path, params={"runner_id": "http://example.test"}).status_code, 422)
        self.assertEqual(self.requests, [])
        for state in ("login_required", "authenticated", "login_required", "unknown"):
            self.sessions[AGY] = state
            response = self.client.get(path, params=params)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {"status": state})
            self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(self.requests, [(AGY, "/internal/runtime/status", f"Bearer {AGY_TOKEN}", {})] * 4)
        self.assertEqual(self._put(AGY, "agy-wrong", "agy-local").status_code, 204)
        self.assertEqual(self.client.get(path, params=params).status_code, 409)
        self.assertEqual(self.client.get(path, params={"runner_id": "agy-wrong"}).json(), {"status": "connection_error"})
        self.assertEqual(self.requests[-1], (CODEX, "/internal/runtime/status", f"Bearer {CODEX_TOKEN}", {}))

    def test_antigravity_login_validates_session_target_and_google_url(self) -> None:
        """공식 Google 동의·승인 코드를 현재 공급자와 로그인 ID에만 전달"""
        path = f"{BASE_URL}/antigravity/account"
        header = {"X-Office-Action": "runtime-antigravity-account"}
        start = {"runner_id": "agy-local", "action": "start"}
        self.assertEqual(self._make_client(authorized=False).post(path, headers=header, json=start).status_code, 401)
        self.assertEqual(self.client.post(path, json=start).status_code, 403)
        self.assertEqual(self.client.post(path, headers=header, json=start).status_code, 409)
        self.assertEqual(self._put(AGY, "agy-local", None).status_code, 204)
        login_id = str(uuid4())
        url = "https://accounts.google.com/o/oauth2/v2/auth?client_id=fixture"
        self.agy_account = {"state": "pending", "login_id": login_id, "auth_url": url}
        response = self.client.post(path, headers=header, json=start)
        self.assertEqual(response.json(), self.agy_account)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(self.requests[-2:], [
            (AGY, "/internal/runtime/status", f"Bearer {AGY_TOKEN}", {"check_account": False}),
            (AGY, "/internal/runtime/antigravity/account", f"Bearer {AGY_TOKEN}", {"action": "start"}),
        ])
        status = {**start, "action": "status", "login_id": login_id}
        self.assertEqual(self.client.post(path, headers=header, json=status).json(), self.agy_account)
        self.assertEqual(self.client.post(path, headers=header, json={**status, "login_id": str(uuid4())}).status_code, 503)
        submit = {**status, "action": "submit", "code": "fixture/one-time+code"}
        self.agy_account = {"state": "authenticated"}
        response = self.client.post(path, headers=header, json=submit)
        self.assertEqual(response.json(), {"state": "authenticated"})
        self.assertEqual(self.requests[-1][3], {key: submit[key] for key in ("action", "login_id", "code")})
        response = self.client.post(path, headers=header, json={**submit, "code": "secret\nfixture"})
        self.assertEqual(response.status_code, 422)
        self.assertNotIn("secret", response.text)
        self.agy_account = {"state": "pending", "login_id": login_id, "auth_url": url.replace("accounts.google.com", "example.test")}
        self.assertEqual(self.client.post(path, headers=header, json=start).status_code, 503)
        self.agy_account["auth_url"] = url + "#"
        self.assertEqual(self.client.post(path, headers=header, json=start).status_code, 503)

    def test_compose_endpoints_are_paired_with_provider_and_fixed_port(self) -> None:
        """운영 설정의 고정 내부 주소와 토큰을 사용하고 임의 호스트 차단"""
        settings = runtime_profiles.RuntimeProfileSettings.model_validate({
            "runners": {
                "codex-compose": {"runtime": CODEX, "host": "pao-codex-internal", "port": 8081},
                "antigravity-compose": {"runtime": AGY, "host": "pao-antigravity-internal", "port": 8080},
            },
        })
        with patch.dict(os.environ, {"AGENT_SERVER_RUNNER_CODEX_COMPOSE_TOKEN": CODEX_TOKEN}):
            runner = runner_link(settings, CODEX, "codex-compose")
            with patch("app.modules.runtimes.runner_transport.HTTPConnection") as connection:
                connection.return_value.getresponse.return_value.status = 503
                with self.assertRaises(RunnerRequestError):
                    runner.account_status(CODEX)
                connection.assert_called_once_with("pao-codex-internal", 8081, timeout=5)
        for host, port in (("https://example.test", 8081), ("pao-codex-internal", 8080), ("pao-antigravity-internal", 8081)):
            with self.assertRaises(ValueError):
                runtime_profiles.RuntimeRunnerDefinition(runtime=CODEX, host=host, port=port)
        # 구독 실행기에서만 Compose 주소를 허용하고 다른 실행기의 기존 루프백 경계 유지
        for client_type in (FixtureRunnerClient, WorkspaceRunnerClient):
            with self.assertRaises(ValueError):
                client_type(port=8081, host="pao-codex-internal", token=CODEX_TOKEN)

    def test_codex_account_actions_require_session_header_and_current_binding(self) -> None:
        """관리 세션, 변경 헤더, 요청 형식과 등록된 실행기 일치 검증"""
        path = f"{BASE_URL}/codex/account"
        header = {"X-Office-Action": "runtime-codex-account"}
        start = {"runner_id": "codex-local", "action": "start"}
        self.assertEqual(self._make_client(authorized=False).post(path, headers=header, json=start).status_code, 401)
        self.assertEqual(self.client.post(path, json=start).status_code, 403)
        self.assertEqual(self.client.post(path, headers=header, json=start).status_code, 409)
        self.assertEqual(self._put(CODEX, "codex-local", None).status_code, 204)
        self.assertEqual(self.client.post(path, headers=header, json={**start, "action": "cancel"}).status_code, 422)
        self.assertEqual(self.client.post(path, headers=header, json={**start, "runner_id": "codex-spare"}).status_code, 409)
        self.assertEqual(self.requests, [])

        response = self.client.post(path, headers=header, json=start)
        self.assertEqual(response.json(), {"state": "login_required"})
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(self.requests, [
            (CODEX, "/internal/runtime/status", f"Bearer {CODEX_TOKEN}", {"check_account": False}),
            (CODEX, "/internal/runtime/codex/account", f"Bearer {CODEX_TOKEN}", {"action": "start"}),
        ])

    def test_codex_approval_url_is_only_returned_for_official_login_start(self) -> None:
        """공식 승인 URL과 루프백 콜백만 허용하며 상태 응답에 링크가 섞이면 차단"""
        self.assertEqual(self._put(CODEX, "codex-local", None).status_code, 204)
        url = "https://auth.openai.com/oauth/authorize?redirect_uri=http%3A%2F%2F127.0.0.1%3A1455%2Fauth%2Fcallback"
        self.codex_account = {"state": "pending", "login_id": str(uuid4()), "auth_url": url}
        path = f"{BASE_URL}/codex/account"
        header = {"X-Office-Action": "runtime-codex-account"}
        start = {"runner_id": "codex-local", "action": "start"}
        response = self.client.post(path, headers=header, json=start)
        self.assertEqual(response.json(), self.codex_account)
        self.assertNotIn(CODEX_TOKEN, response.text)
        self.assertEqual(self.client.post(path, headers=header, json={**start, "action": "status"}).status_code, 503)
        for invalid in (url.replace("auth.openai.com", "example.test"), url.replace("127.0.0.1", "example.test")):
            self.codex_account["auth_url"] = invalid
            response = self.client.post(path, headers=header, json=start)
            self.assertEqual(response.status_code, 503)
            self.assertNotIn("example.test", response.text)

    def test_codex_models_and_effort_persist_without_opening_execution(self) -> None:
        """계정 목록의 모델과 강도만 저장하고 재조회 및 비용 차단 확인"""
        listing = "/api/runtime/codex/models"
        path = "/api/runtime/profiles/codex-read/codex"
        headers = {"X-Office-Action": "runtime-codex-update"}
        selection = {"model_id": "codex-test", "effort": "minimal"}
        body = {"selection": selection, "expected": None}
        self.assertEqual(self.client.get(listing).status_code, 503)
        self.assertEqual(self._put(CODEX, "codex-local", None).status_code, 204)
        self.assertEqual(self._make_client(authorized=False).get(listing).status_code, 401)
        response = self.client.get(listing)
        self.assertEqual(response.json(), self.codex_models)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(self.client.put(path, json=body).status_code, 403)
        wrong_profile = "/api/runtime/profiles/antigravity-read/codex"
        self.assertEqual(self.client.put(wrong_profile, headers=headers, json=body).status_code, 404)
        for invalid in ({"model_id": "other-model", "effort": None}, {"model_id": "codex-test", "effort": "medium"}):
            self.assertEqual(self.client.put(path, headers=headers, json={**body, "selection": invalid}).status_code, 422)
        saved = self.client.put(path, headers=headers, json=body)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()["codex"], selection)
        self.assertFalse(saved.json()["ready"])
        self.assertEqual(saved.json()["error_code"], "credits_not_blocked")
        self.assertEqual(self.client.put(path, headers=headers, json=body).status_code, 409)
        response = self._make_client().get("/api/runtime/profiles").json()
        profile = next(item for item in response["profiles"] if item["profile_id"] == "codex-read")
        self.assertEqual(profile["codex"], selection)
        self.assertFalse(profile["ready"])
        default = {"model_id": "codex-test", "effort": None}
        self.assertEqual(self.client.put(path, headers=headers, json={"selection": default, "expected": selection}).status_code, 200)
        self.assertEqual(runtime_profiles.load_runtime_profiles().profiles["codex-read"].codex.model_dump(), default)
        self.assertTrue(all(not url.endswith("/execute") for _, url, _, _ in self.requests))
        self.assertTrue(all("codex" not in payload for _, url, _, payload in self.requests if url.endswith("/readiness")))

    def test_codex_save_revalidates_account_and_rejects_changed_binding(self) -> None:
        """저장 직전 목록 재검증과 검증 중 실행기 변경 충돌 확인"""
        self.assertEqual(self._put(CODEX, "codex-local", None).status_code, 204)
        listing = "/api/runtime/codex/models"
        path = "/api/runtime/profiles/codex-read/codex"
        headers = {"X-Office-Action": "runtime-codex-update"}
        body = {"selection": {"model_id": "codex-test", "effort": None}, "expected": None}
        models = self.codex_models
        self.assertEqual(self.client.get(listing).json(), models)
        self.codex_models = {"models": [], "error_code": "authentication"}
        self.assertEqual(self.client.put(path, headers=headers, json=body).status_code, 503)
        self.codex_models = {"models": [{"model_id": "another-model", "efforts": []}]}
        self.assertEqual(self.client.put(path, headers=headers, json=body).status_code, 422)

        def change_binding(_settings: runtime_profiles.RuntimeProfileSettings) -> CodexModelCatalog:
            """목록 검증 동안 다른 실행기가 등록된 상태를 모사"""
            runtime_profiles.save_runner_binding(CODEX, "codex-spare", expected="codex-local")
            return CodexModelCatalog.model_validate(models)

        with patch.object(runtime_routes, "_codex_catalog", side_effect=change_binding):
            self.assertEqual(self.client.put(path, headers=headers, json=body).status_code, 409)
        self.assertIsNone(runtime_profiles.load_runtime_profiles().profiles["codex-read"].codex)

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
