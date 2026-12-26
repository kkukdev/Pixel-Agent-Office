"""고정 PM 스냅샷의 QA 승인·재작업·거절을 실제 큐와 모의 공급자로 검증"""

import json
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from httpx2 import Response
from sqlalchemy import text

from app.modules.orchestration import snapshot_qa_router, snapshot_qa_service
from app.modules.providers.provider_settings import ModelReference, RoleModels
from app.modules.runtimes import gemini_qa, runtime_profiles
from app.modules.tasks import command_runner, runtime_execution
from test_runtime_ui import AUTOMATIC_PLAN, PLAN_HEADERS, PLAN_STEPS, PROJECT, PROJECT_ID, RuntimeScreenFixture


SHA = "a" * 40
EVIDENCE_HEADERS = {"X-Office-Action": "snapshot-qa-submit"}
DECISION_HEADERS = {"X-Office-Action": "snapshot-qa-decide"}


class SnapshotQaFlowTests(RuntimeScreenFixture):
    """임시 SQLite에서 읽기 결과, 구조화된 Gemini 판정과 사용자 결정 검증"""

    def setUp(self) -> None:
        """QA 모델만 Gemini로 설정하고 API·CLI 모의 호출 준비"""
        super().setUp()
        resolve_models = runtime_profiles.resolve_role_models
        qa_models = RoleModels(primary=ModelReference(provider="gemini", model_id="fixture-qa", max_tokens=256))
        self.enterContext(patch.object(runtime_profiles, "resolve_role_models", side_effect=lambda role, *_: (
            qa_models if role == "qa" else resolve_models(role)
        )))
        self.permissions = self.enterContext(patch.object(
            snapshot_qa_router, "get_reviewable_repositories", return_value={PROJECT_ID: PROJECT},
        ))
        self.enterContext(patch.object(snapshot_qa_service, "load_runtime_profiles", self.rules))
        self.enterContext(patch.object(snapshot_qa_service, "load_agent_settings", return_value=self.agents))
        self.gemini = self.enterContext(patch.object(gemini_qa, "complete_model_text"))

    def _start(self) -> tuple[str, str]:
        """승인된 프로젝트의 QA 계획을 등록하고 최초 CLI 산출물 완료"""
        parent = self._enqueue(
            role_id="pm", routing_mode="orchestrated", project_id=PROJECT_ID, runtime=AUTOMATIC_PLAN,
            snapshot_qa=True, web_search_mode="off",
        )
        with patch.object(command_runner, "complete_model_text", return_value=json.dumps({"steps": PLAN_STEPS[:1]})) as planner:
            self.assertEqual(command_runner.run_next_command_task(role_id="pm"), (parent, "waiting_children"))
            self.assertIn("최종 산출물 단계 하나", planner.call_args.kwargs["messages"][0]["content"])
        final_step, = self.client.get(f"/api/tasks/{parent}/plan").json()
        source = final_step["task_id"]
        self.assertEqual(self._run(source), (source, "completed"))
        self.assertEqual(self._status(parent)["status"], "waiting_evidence")
        self.assertEqual(self._status(parent)["snapshot_sha"], SHA)
        return parent, source

    def _status(self, parent: str) -> dict:
        """부모 작업 상세의 공개 QA 상태 반환"""
        return self.client.get(f"/api/tasks/{parent}").json()["snapshot_qa"]

    def _materials(self, source: str, *, sha: str = SHA, confirm_send: bool = True) -> dict:
        """저장소 접근 없이 승인된 합성 diff·테스트 자료 구성"""
        return {"source_task_id": source, "confirm_send": confirm_send, "evidence": {
            "snapshot_sha": sha,
            "diff": {"snapshot_sha": sha, "files": [
                {"path": "src/layout.txt", "patch": "@@ -1 +1 @@\n-old line\n+new line"},
            ]},
            "test_report": {"snapshot_sha": sha, "checks": [{"name": "layout", "passed": 2, "failed": 0, "skipped": 0}]},
        }}

    def _send(self, parent: str, source: str, *, sha: str = SHA, confirm_send: bool = True) -> Response:
        """명시 전송 확인으로 검토 노드 접수"""
        return self.client.post(
            f"/api/tasks/{parent}/snapshot-qa/evidence", headers=EVIDENCE_HEADERS,
            json=self._materials(source, sha=sha, confirm_send=confirm_send),
        )

    def _decide(self, parent: str, review: str, decision: str) -> Response:
        """현재 검토 ID로 사용자 결정을 한 건 전송"""
        return self.client.post(f"/api/tasks/{parent}/snapshot-qa/decision", headers=DECISION_HEADERS, json={
            "review_task_id": review, "decision": decision,
        })

    def _review(self, parent: str, source: str, verdict: str) -> str:
        """실제 QA 워커를 통과시켜 근거 있는 Gemini 모의 응답 처리"""
        response = self._send(parent, source)
        self.assertEqual(response.status_code, 202, response.text)
        review = response.json()["review_task_id"]
        self.gemini.return_value = json.dumps({
            "snapshot_sha": SHA, "verdict": verdict, "summary": "검토 결과",
            "findings": [{"evidence_ref": "diff:src/layout.txt", "description": "배치 점검 필요"}] if verdict == "fail" else [],
        })
        claimed = runtime_execution.claim_next_runtime_command("qa")
        assert claimed is not None
        self.assertEqual(claimed.task.task_id, review)
        self.assertEqual(runtime_execution.execute_claimed_runtime_command(claimed), (review, "completed"))
        payload = json.loads(self.gemini.call_args.args[2][1]["content"])
        self.assertEqual(payload["snapshot_sha"], SHA)
        return review

    def test_approved_rework_and_final_adoption_extend_same_dag_once(self) -> None:
        """한 번의 재작업 승인과 재검토 통과 뒤 사용자 채택으로 부모 완료"""
        parent, source = self._start()
        first_review = self._review(parent, source, "fail")
        self.assertEqual(self._status(parent)["status"], "rework_requested")
        self.assertIsNone(runtime_execution.claim_next_runtime_command("developer"))
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self._decide(parent, first_review, "approve").status_code, range(2)))
        self.assertEqual(sorted(results), [200, 409])
        rework = self._status(parent)["source_task_id"]
        with patch.object(command_runner, "complete_model_text", return_value="수정 제안") as api:
            self.assertEqual(self._run(rework), (rework, "completed"))
        handoffs = json.loads(api.call_args.args[2][-1]["content"])["prerequisite_results"]
        self.assertIn("승인 자료 요약", handoffs)
        self.assertIn("배치 점검 필요", " ".join(handoffs))

        final_review = self._review(parent, rework, "pass")
        self.assertEqual(self._status(parent)["status"], "awaiting_approval")
        self.assertEqual(self.client.get(f"/api/tasks/{parent}").json()["status"], "waiting_children")
        self.assertEqual(self._decide(parent, first_review, "reject").status_code, 409)
        self.assertEqual(self._decide(parent, final_review, "approve").json()["status"], "approved")
        self.assertEqual(self.client.get(f"/api/tasks/{parent}").json()["status"], "completed")
        plan = self.client.get(f"/api/tasks/{parent}/plan").json()
        self.assertEqual([step["task_id"] for step in plan], [source, first_review, rework, final_review])
        prior = set()
        for step in plan:
            self.assertTrue(set(step["depends_on"]) <= prior)
            prior.add(step["task_id"])
        self.assertEqual(self.gemini.call_count, 2)
        with self.engine.connect() as connection:
            decisions = connection.execute(text("SELECT decision FROM pm_snapshot_reviews ORDER BY rowid")).scalars().all()
        self.assertEqual(decisions, ["approve", "approve"])
        self.runner.execute.assert_called_once()

    def test_user_rejection_stops_after_pass_or_rework_request(self) -> None:
        """사용자 거절 시 새 실행 없이 부모 종료 및 재승인 차단"""
        for verdict in ("pass", "fail"):
            with self.subTest(verdict=verdict):
                parent, source = self._start()
                review = self._review(parent, source, verdict)
                self.assertEqual(self._decide(parent, review, "reject").json()["status"], "rejected")
                self.assertEqual(self.client.get(f"/api/tasks/{parent}").json()["error_code"], "qa_rejected")
                self.assertEqual(self._decide(parent, review, "approve").status_code, 409)
                self.assertIsNone(runtime_execution.claim_next_runtime_command("developer"))

    def test_two_failed_reworks_reach_cap_without_another_call(self) -> None:
        """두 재작업을 초과하지 않고 마지막 실패 판정에서 계획 종료"""
        parent, source = self._start()
        for count in range(3):
            review = self._review(parent, source, "fail")
            self.assertEqual(self._status(parent)["rework_count"], count)
            if count < 2:
                decision = self._decide(parent, review, "approve")
                self.assertEqual(decision.status_code, 200, decision.text)
                source = decision.json()["source_task_id"]
                with patch.object(command_runner, "complete_model_text", return_value="수정 제안"):
                    self.assertEqual(self._run(source), (source, "completed"))
        self.assertEqual(self.gemini.call_count, 3)
        self.assertEqual(self._status(parent)["status"], "exhausted")
        self.assertEqual(self.client.get(f"/api/tasks/{parent}").json()["error_code"], "qa_rework_limit")
        self.assertEqual(self._decide(parent, review, "approve").status_code, 409)
        self.assertIsNone(runtime_execution.claim_next_runtime_command("developer"))

    def test_invalid_materials_and_malformed_verdict_fail_closed(self) -> None:
        """허용 범위와 전송 승인을 검증하고 잘못된 판정으로 재작업 생성 방지"""
        parent, source = self._start()
        self.assertEqual(self._send(parent, source, sha="b" * 40).status_code, 422)
        self.assertEqual(self._send(parent, source, confirm_send=False).status_code, 422)
        self.permissions.return_value = {}
        self.assertEqual(self._send(parent, source).status_code, 404)
        self.permissions.return_value = {PROJECT_ID: PROJECT}
        self.assertEqual(self._send(parent, parent).status_code, 409)
        self.gemini.assert_not_called()
        materials = self._materials(source)
        materials["evidence"]["diff"]["files"].append({"path": ".env", "patch": "@@ -1 +1 @@\n-old\n+password=fixture-marker"})
        self.assertEqual(self.client.post(
            f"/api/tasks/{parent}/snapshot-qa/evidence", headers=EVIDENCE_HEADERS, json={**materials, "confirm_send": 1},
        ).status_code, 422)
        accepted = self.client.post(f"/api/tasks/{parent}/snapshot-qa/evidence", headers=EVIDENCE_HEADERS, json=materials)
        self.assertEqual(accepted.status_code, 202, accepted.text)
        review = accepted.json()["review_task_id"]
        self.assertEqual(self._send(parent, source).status_code, 409)
        self.gemini.return_value = "{malformed}"
        claimed = runtime_execution.claim_next_runtime_command("qa")
        assert claimed is not None
        self.assertEqual(runtime_execution.execute_claimed_runtime_command(claimed), (review, "failed"))
        self.assertEqual(self._status(parent)["status"], "failed")
        self.assertEqual(self._decide(parent, review, "approve").status_code, 409)
        self.assertEqual(len(self.client.get(f"/api/tasks/{parent}/plan").json()), 2)
        with self.engine.connect() as connection:
            self.assertIsNone(connection.execute(text("SELECT result_json FROM pm_snapshot_reviews")).scalar_one())
            persisted = connection.execute(text("SELECT evidence_json FROM pm_snapshot_reviews")).scalar_one()
            self.assertNotIn("fixture-marker", persisted)
            self.assertEqual(json.loads(json.loads(persisted)["payload"])["omitted_files"], 1)
        self.gemini.assert_called_once()

    def test_insufficient_evidence_ends_plan_without_rework(self) -> None:
        """근거 부족 판정은 저장하되 재작업을 승인 대상으로 만들지 않음"""
        parent, source = self._start()
        review = self._review(parent, source, "insufficient_evidence")
        self.assertEqual(self._status(parent)["result"]["verdict"], "insufficient_evidence")
        self.assertEqual(self.client.get(f"/api/tasks/{parent}").json()["error_code"], "qa_insufficient_evidence")
        self.assertEqual(self._decide(parent, review, "approve").status_code, 409)

    def test_qa_requires_a_single_final_source_in_new_plan(self) -> None:
        """최종 산출물 두 개를 가리키는 계획은 부모와 하위 행을 변경하지 않고 거절"""
        parent = self._enqueue(
            role_id="pm", routing_mode="orchestrated", project_id=PROJECT_ID, runtime=AUTOMATIC_PLAN, snapshot_qa=True,
        )
        plan = [PLAN_STEPS[0], {**PLAN_STEPS[1], "depends_on": []}]
        response = self.client.post(f"/api/tasks/{parent}/plan", headers=PLAN_HEADERS, json={"steps": plan})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.client.get(f"/api/tasks/{parent}/plan").json(), [])
        self.assertEqual(self.client.get(f"/api/tasks/{parent}").json()["status"], "queued")
