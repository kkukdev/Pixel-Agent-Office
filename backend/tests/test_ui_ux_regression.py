"""PC·모바일 UI/UX 개편 및 픽셀 오피스 동기화 회귀 검증 테스트.

실행 명령 (프로젝트 루트 기준):
    uv run --directory backend python -m unittest discover -s tests -v
"""

from __future__ import annotations

import pathlib
import re
import sys
import unittest

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
FRONTEND_SRC = REPO_ROOT / "frontend" / "src"
FRONTEND_ASSETS = REPO_ROOT / "frontend" / "public" / "assets"

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.modules.agents.agent_settings import OFFICE_SEAT_IDS, load_agent_settings  # noqa: E402
from app.main import _extract_task_summary_fields, app  # noqa: E402


class UiUxRegressionTests(unittest.TestCase):
    def test_fifteen_seat_ids_match_between_backend_and_frontend(self) -> None:
        """AT-09: 백엔드 허용 좌석 15개와 프런트엔드 PixiJS 좌석 ID가 1:1 일치해야 한다."""
        placement_source = (
            FRONTEND_SRC / "engine" / "world" / "officeFurniturePlacements.ts"
        ).read_text(encoding="utf-8")

        raw_ids = set(re.findall(r"id:\s*['\"`]([^'\"`]+)['\"`]", placement_source))
        frontend_ids: set[str] = {"office-upper-top-center"}
        for raw_id in raw_ids:
            if "${side}" in raw_id:
                frontend_ids.add(raw_id.replace("${side}", "left"))
                frontend_ids.add(raw_id.replace("${side}", "right"))
            elif "${columnKey}" in raw_id:
                frontend_ids.add(raw_id.replace("${columnKey}", "left"))
                frontend_ids.add(raw_id.replace("${columnKey}", "right"))
            else:
                frontend_ids.add(raw_id)

        backend_ids = set(OFFICE_SEAT_IDS)
        self.assertEqual(len(backend_ids), 15)
        self.assertEqual(frontend_ids, backend_ids)

    def test_example_agent_settings_loads_with_expanded_character_appearances(self) -> None:
        """확장된 12종 캐릭터 외형(0..11)과 15석 예제 설정이 유효하게 파싱되어야 한다."""
        settings = load_agent_settings(REPO_ROOT / "config" / "agents.example.yaml")
        self.assertEqual(len(settings.roles), 6)

        seats = [seat for role in settings.roles for seat in role.seats]
        self.assertEqual(len(seats), 15)
        self.assertEqual({seat.seat_id for seat in seats}, set(OFFICE_SEAT_IDS))
        self.assertTrue(all(0 <= seat.appearance <= 11 for seat in seats))

    def test_all_referenced_frontend_png_assets_exist(self) -> None:
        """프런트엔드에서 참조하는 모든 픽셀 에셋과 12종 캐릭터 시트가 존재해야 한다."""
        missing: list[str] = []

        for source_file in FRONTEND_SRC.rglob("*.ts*"):
            text = source_file.read_text(encoding="utf-8")
            for rel in re.findall(r"assets/([a-zA-Z0-9_./-]+\.png)", text):
                if not (FRONTEND_ASSETS / rel).exists():
                    missing.append(rel)
            for rel in re.findall(r"\$\{base\}([a-zA-Z0-9_./-]+\.png)", text):
                if not (FRONTEND_ASSETS / rel).exists():
                    missing.append(rel)
            for filename in re.findall(r"\$\{assetBase\}([a-zA-Z0-9_./-]+\.png)", text):
                rel = f"custom/{filename}"
                if not (FRONTEND_ASSETS / rel).exists():
                    missing.append(rel)

        for index in range(12):
            rel = f"characters/char_{index}.png"
            if not (FRONTEND_ASSETS / rel).exists():
                missing.append(rel)

        self.assertEqual(missing, [], f"누락된 픽셀 에셋: {missing}")

    def test_task_summary_fields_extraction_covers_all_task_kinds(self) -> None:
        """작업 목록 요약 API 확장 필드가 4가지 작업 유형 모두를 호환 처리해야 한다."""
        review_fields = _extract_task_summary_fields(
            {
                "review_pull_number": 130,
                "command_role_id": None,
                "command_instruction": None,
                "research_schedule_id": None,
                "permission_mode": "B",
                "created_at": "2026-12-13 12:30:00",
            }
        )
        self.assertEqual(review_fields["task_kind"], "review")
        self.assertEqual(review_fields["role_id"], "developer")
        self.assertEqual(review_fields["summary"], "PR #130 리뷰")
        self.assertEqual(review_fields["created_at"], "2026-12-13T12:30:00Z")

        command_fields = _extract_task_summary_fields(
            {
                "review_pull_number": None,
                "command_role_id": "pm",
                "command_instruction": "보안 점검 보고서 작성\n세부 항목 포함",
                "research_schedule_id": None,
                "permission_mode": "A",
                "created_at": "2026-12-13T12:30:00Z",
            }
        )
        self.assertEqual(command_fields["task_kind"], "command")
        self.assertEqual(command_fields["role_id"], "pm")
        self.assertEqual(command_fields["summary"], "보안 점검 보고서 작성")

        research_fields = _extract_task_summary_fields(
            {
                "review_pull_number": None,
                "command_role_id": "researcher",
                "command_instruction": "일일 보안 동향",
                "research_schedule_id": "sched-1",
                "permission_mode": "B",
                "created_at": None,
            }
        )
        self.assertEqual(research_fields["task_kind"], "research")
        self.assertEqual(research_fields["role_id"], "researcher")

        generic_fields = _extract_task_summary_fields(
            {
                "review_pull_number": None,
                "command_role_id": None,
                "command_instruction": None,
                "research_schedule_id": None,
                "permission_mode": "C",
                "created_at": None,
            }
        )
        self.assertEqual(generic_fields["task_kind"], "task")
        self.assertIsNone(generic_fields["role_id"])

    def test_frontend_security_and_dialog_hygiene(self) -> None:
        """안전한 마크다운 렌더링과 공통 확인 다이얼로그 사용 원칙이 유지되어야 한다."""
        for source_file in FRONTEND_SRC.rglob("*.ts*"):
            text = source_file.read_text(encoding="utf-8")
            self.assertNotIn("window.confirm", text, f"window.confirm 잔존: {source_file}")
            self.assertNotIn("dangerouslySetInnerHTML", text, f"dangerouslySetInnerHTML 사용: {source_file}")
            self.assertNotIn("rehype-raw", text, f"rehype-raw 사용: {source_file}")

        viewer_source = (
            FRONTEND_SRC / "features" / "tasks" / "TaskResultViewer.tsx"
        ).read_text(encoding="utf-8")
        self.assertIn("!trimmed.startsWith('//')", viewer_source)

    def test_fastapi_routes_registered(self) -> None:
        """주요 API 엔드포인트가 OpenAPI 스키마에 정상 등록되어야 한다."""
        route_paths = set(app.openapi()["paths"].keys())
        self.assertIn("/api/tasks", route_paths)
        self.assertIn("/api/tasks/{task_id}", route_paths)
        self.assertIn("/api/events", route_paths)
        self.assertIn("/api/office/agents", route_paths)
        self.assertIn("/api/office/developer-status", route_paths)
        self.assertIn("/api/research-schedules", route_paths)
        self.assertIn("/api/model-settings", route_paths)


if __name__ == "__main__":
    unittest.main()
