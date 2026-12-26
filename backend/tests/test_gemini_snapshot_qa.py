"""승인된 스냅샷 QA 요청 및 기존 Gemini 텍스트 호출의 HTTP 경계 회귀 검증"""

import json
import unittest
from unittest.mock import patch

import httpx2
from pydantic import ValidationError

from app.infrastructure.llm import gemini, llm_providers
from app.infrastructure.llm.llm import LLMProviderError
from app.modules.providers.provider_settings import ModelReference, RoleModels
from app.modules.runtimes import gemini_qa
from app.modules.runtimes.qa_contracts import ApprovedQaSnapshot, QaFileDiff, QaSnapshotDiff, QaTestCheck, QaTestReport


SNAPSHOT_SHA = "a" * 40
PATCH = "@@ -1 +1 @@ calculate\r\n-return 1\r\n+return 2"
MODEL_ID = "gemini-2.5-flash"


class GeminiSnapshotQaTests(unittest.TestCase):
    """설치된 Gemini 어댑터는 그대로 사용하고 인증과 HTTP만 모의 처리"""

    def setUp(self) -> None:
        """QA 역할 모델과 외부 HTTP 응답을 테스트 경계에 연결"""
        models = RoleModels(primary=ModelReference(provider="gemini", model_id=MODEL_ID, max_tokens=1024))
        self.models = self.enterContext(patch.object(gemini_qa, "resolve_role_models", return_value=models))
        self.key = self.enterContext(patch.object(llm_providers, "read_provider_key", return_value="test-api-key"))
        self.post = self.enterContext(patch.object(gemini, "post_provider_json"))
        self._set_result()

    def _materials(
        self, *, files: tuple[QaFileDiff, ...] | None = None, checks: tuple[QaTestCheck, ...] | None = None,
    ) -> ApprovedQaSnapshot:
        """실저장소를 사용하지 않는 승인 QA 스냅샷 구성"""
        return ApprovedQaSnapshot(
            snapshot_sha=SNAPSHOT_SHA,
            diff=QaSnapshotDiff(
                snapshot_sha=SNAPSHOT_SHA, files=(QaFileDiff(path="app/calculate.py", patch=PATCH),) if files is None else files,
            ),
            test_report=QaTestReport(
                snapshot_sha=SNAPSHOT_SHA,
                checks=(QaTestCheck(name="unit", passed=3, failed=0, skipped=0),) if checks is None else checks,
            ),
        )

    def _set_response(self, text: str, *, finish_reason: str = "STOP") -> None:
        """기존 어댑터가 처리하는 정상 텍스트 후보 응답 구성"""
        self.post.return_value = httpx2.Response(200, json={
            "candidates": [{"finishReason": finish_reason, "content": {"parts": [
                {"text": "추론 출력 제외 확인", "thought": True}, {"text": text},
            ]}}],
        })

    def _set_result(self, **overrides: object) -> None:
        """구조화 검토 결과를 생성하고 특정 필드만 교체"""
        self._set_response(json.dumps({
            "snapshot_sha": SNAPSHOT_SHA, "verdict": "pass", "summary": "제공된 자료의 검토 완료", "findings": [],
            **overrides,
        }, ensure_ascii=False))

    def _assert_error(self, code: str, materials: ApprovedQaSnapshot) -> None:
        """QA 평가를 실행하고 분류된 실패 코드 확인"""
        with self.assertRaises(LLMProviderError) as raised:
            gemini_qa.evaluate_gemini_snapshot(materials)
        self.assertEqual(raised.exception.code, code)

    def test_existing_api_transmits_bounded_snapshot_and_structured_schema(self) -> None:
        """기존 키·엔드포인트·토큰 한도를 사용하고 필요한 근거와 구조화 옵션만 전송"""
        result = gemini_qa.evaluate_gemini_snapshot(self._materials())
        self.assertEqual((result.snapshot_sha, result.verdict), (SNAPSHOT_SHA, "pass"))
        self.models.assert_called_once_with("qa", None)
        self.key.assert_called_once_with("GEMINI_API_KEY")
        self.post.assert_called_once()
        self.assertEqual(self.post.call_args.args[0], f"{gemini.MODELS_URL}/{MODEL_ID}:generateContent")
        request = self.post.call_args.kwargs
        self.assertEqual(request["headers"], {"x-goog-api-key": "test-api-key"})
        payload = request["payload"]
        self.assertNotIn("tools", payload)
        self.assertEqual(payload["generationConfig"]["responseMimeType"], "application/json")
        self.assertEqual(payload["generationConfig"]["maxOutputTokens"], 1024)
        schema = payload["generationConfig"]["responseJsonSchema"]
        self.assertEqual(set(schema["required"]), {"snapshot_sha", "verdict", "summary", "findings"})
        evidence = json.loads(payload["contents"][0]["parts"][0]["text"])
        self.assertEqual(evidence, {
            "snapshot_sha": SNAPSHOT_SHA,
            "diff": [{"ref": "diff:app/calculate.py", "patch": "@@ -1 +1 @@\n-return 1\n+return 2"}],
            "test_report": [{"ref": "test:unit", "passed": 3, "failed": 0, "skipped": 0}],
            "omitted_files": 0,
            "omitted_checks": 0,
        })

    def test_existing_text_request_preserves_payload_and_response(self) -> None:
        """일반 Gemini 호출의 생성 설정·메시지 매핑·텍스트 추출 회귀 확인"""
        self._set_response("기존 텍스트 응답")
        output = llm_providers.complete_model_text(
            "gemini", f"models/{MODEL_ID}", [{"role": "system", "content": "지시"}, {"role": "user", "content": "질문"}],
            max_tokens=256,
        )
        self.assertEqual(output, "기존 텍스트 응답")
        self.assertEqual(self.post.call_args.kwargs["payload"], {
            "generationConfig": {"maxOutputTokens": 256},
            "systemInstruction": {"parts": [{"text": "지시"}]},
            "contents": [{"role": "user", "parts": [{"text": "질문"}]}],
        })

    def test_inconsistent_snapshot_paths_and_excess_fields_are_rejected(self) -> None:
        """자료 버전 불일치, 절대 경로·경로 이탈·원본 로그를 계약에서 거절"""
        original = self._materials()
        for field in ("diff", "test_report"):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                data = original.model_dump()
                data[field]["snapshot_sha"] = "b" * 40
                ApprovedQaSnapshot.model_validate(data)
        for path in ("../outside.py", "/absolute.py", "C:/file.py", "some\\file.py"):
            with self.subTest(path=path), self.assertRaises(ValidationError):
                QaFileDiff(path=path, patch=PATCH)
        with self.assertRaises(ValidationError) as raised:
            QaTestCheck.model_validate({"name": "unit", "passed": 1, "failed": 0, "skipped": 0, "stdout": "raw-log"})
        self.assertNotIn("raw-log", str(raised.exception))
        self.post.assert_not_called()

    def test_sensitive_files_and_values_are_omitted_before_http(self) -> None:
        """비밀 경로와 비밀 형식의 여러 줄 자료, 검사 식별자를 전송 전에 제외"""
        token = "github_pat_" + "f" * 32
        blocked = (
            QaFileDiff(path="config/.env.dev", patch="secret-only-file"),
            QaFileDiff(path="app/session.py", patch="@@ -0,0 +1,2 @@\n+token = (\n+multiline-secret-value)"),
            QaFileDiff(path="app/other.py", patch=f"@@ -0,0 +1 @@\n+return '{token}'"),
        )
        materials = self._materials(
            files=(*self._materials().diff.files, *blocked),
            checks=(*self._materials().test_report.checks, QaTestCheck(name=token, passed=1, failed=0, skipped=0)),
        )
        self._set_result(verdict="insufficient_evidence")
        self.assertEqual(gemini_qa.evaluate_gemini_snapshot(materials).verdict, "insufficient_evidence")
        evidence = self.post.call_args.kwargs["payload"]["contents"][0]["parts"][0]["text"]
        for value in ("config/.env.dev", "secret-only-file", "app/session.py", "multiline-secret-value", token):
            self.assertNotIn(value, evidence)
        self.assertEqual(json.loads(evidence)["omitted_files"], 3)
        self.assertEqual(json.loads(evidence)["omitted_checks"], 1)
        self._set_result(verdict="pass")
        self._assert_error("invalid_response", materials)

    def test_pass_requires_reviewable_diff_and_complete_successful_tests(self) -> None:
        """테스트 미실행·실패·누락과 변경 자료 미제공에서 통과 판정 거절"""
        for passed, failed, skipped in ((0, 0, 0), (1, 1, 0), (1, 0, 1)):
            with self.subTest(counts=(passed, failed, skipped)):
                checks = (QaTestCheck(name="unit", passed=passed, failed=failed, skipped=skipped),)
                self._assert_error("invalid_response", self._materials(checks=checks))
        self._assert_error("invalid_response", self._materials(checks=()))
        self._assert_error("invalid_response", self._materials(files=()))

    def test_result_shape_identity_and_references_are_verified_locally(self) -> None:
        """스키마 위반·스냅샷 오인·존재하지 않는 근거를 결과로 반환하지 않음"""
        good_finding = {"evidence_ref": "diff:app/calculate.py", "description": "경계값 확인 필요"}
        for invalid in (
            {"snapshot_sha": "b" * 40},
            {"verdict": "failed"},
            {"summary": " "},
            {"verdict": "fail", "findings": []},
            {"verdict": "pass", "findings": [good_finding]},
            {"verdict": "fail", "findings": [{**good_finding, "evidence_ref": "test:unknown"}]},
            {"unexpected": True},
        ):
            with self.subTest(invalid=invalid):
                self._set_result(**invalid)
                self._assert_error("invalid_response", self._materials())
        self._set_response("비구조화 결과")
        self._assert_error("invalid_response", self._materials())
        self._set_result(verdict="fail", findings=[good_finding])
        result = gemini_qa.evaluate_gemini_snapshot(self._materials())
        self.assertEqual((result.verdict, result.findings[0].evidence_ref), ("fail", good_finding["evidence_ref"]))

    def test_invalid_or_oversized_evidence_never_reaches_provider(self) -> None:
        """잘린 헝크·전송 예산 초과·자료가 전혀 없는 경우 외부 요청 차단"""
        malformed = (QaFileDiff(path="app/a.py", patch="@@ -1,2 +1,2 @@\n-return 1\n+return 3"),)
        oversized = tuple(
            QaFileDiff(path=f"app/file_{index}.py", patch="@@ -0,0 +1 @@\n+" + "값" * 12000)
            for index in range(3)
        )
        for materials in (self._materials(files=malformed), self._materials(files=oversized), self._materials(files=(), checks=())):
            self._assert_error("invalid_request", materials)
        self.post.assert_not_called()
        self.key.assert_not_called()

    def test_non_gemini_model_and_provider_limit_do_not_fall_back(self) -> None:
        """다른 공급자로 QA 자료가 넘어가지 않고 Gemini 호출 제한도 기존 코드로 전달"""
        initial = self.models.return_value
        self.models.return_value = RoleModels(primary=ModelReference(provider="nvidia", model_id="test-model"))
        self._assert_error("configuration", self._materials())
        self.post.assert_not_called()
        self.models.return_value = initial
        self.post.return_value = httpx2.Response(429)
        self._assert_error("rate_limit", self._materials())
        self.post.assert_called_once()
