import json
import os
import unittest
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

import syllabus_parser
from main import app


class SyllabusPipelineTests(unittest.IsolatedAsyncioTestCase):
    async def test_unstructured_text_uses_live_ai_rows_when_available(self):
        response = {
            "rows": [{
                "subject_name": "Physics",
                "unit_name": "Mechanics",
                "chapter_name": "Motion",
                "topic_name": "Vectors",
                "difficulty": "easy",
                "estimated_minutes": 40,
                "importance": "high"
            }]
        }
        with patch.object(
            syllabus_parser.ai_service,
            "call_llm",
            new=AsyncMock(return_value=json.dumps(response))
        ):
            rows, source = await syllabus_parser.analyze_unstructured_rows(
                "Unit 1: Motion\n1. Vectors",
                exam_name="Physics Exam",
                api_key="configured-test-key"
            )

        self.assertEqual(source, "live_ai")
        self.assertEqual(rows[0]["topic_name"], "Vectors")
        self.assertEqual(rows[0]["subject_name"], "Physics")

    async def test_gemini_multimodal_image_or_scanned_pdf_extraction(self):
        nested_gemini_json = """```json
        {
          "subjects": [
            {
              "subject_name": "Biology",
              "units": [
                {
                  "unit_name": "Cell Biology",
                  "chapters": [
                    {
                      "chapter_name": "Cell Division",
                      "topics": [
                        {"topic_name": "Mitosis & Meiosis", "difficulty": "medium", "estimated_minutes": 45, "importance": "high"}
                      ]
                    }
                  ]
                }
              ]
            }
          ]
        }
        ```"""
        with patch.object(
            syllabus_parser.ai_manager,
            "call_llm_with_file",
            new=AsyncMock(return_value={"success": True, "text": nested_gemini_json, "provider": "Gemini"})
        ):
            rows, source = await syllabus_parser.analyze_unstructured_rows(
                "",
                exam_name="NEET Exam",
                api_key="AIzaSyDummyKeyForTest123",
                file_bytes=b"%PDF-1.4 scanned",
                mime_type="application/pdf"
            )

        self.assertEqual(source, "live_ai")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["subject_name"], "Biology")
        self.assertEqual(rows[0]["topic_name"], "Mitosis & Meiosis")

    async def test_fallback_does_not_invent_topics_for_empty_text(self):
        with patch.object(
            syllabus_parser.ai_service,
            "call_llm",
            new=AsyncMock(return_value=None)
        ):
            rows, source = await syllabus_parser.analyze_unstructured_rows(
                "",
                exam_name="Empty Exam"
            )

        self.assertEqual(source, "heuristic")
        self.assertEqual(rows, [])

    def test_sample_pdf_xlsx_csv_syllabus_parsing(self):
        base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "sample_syllabi"))
        pdf_path = os.path.join(base_dir, "ssc_cgl_syllabus.pdf")
        xlsx_path = os.path.join(base_dir, "board_exam_syllabus.xlsx")
        csv_path = os.path.join(base_dir, "jee_competitive_syllabus.csv")

        with open(pdf_path, "rb") as f:
            pdf_res = syllabus_parser.parse_and_preview_syllabus(f.read(), "ssc_cgl_syllabus.pdf", "SSC CGL")
        self.assertEqual(pdf_res["summary"]["total_rows"], 11)
        self.assertEqual(pdf_res["summary"]["valid_rows"], 11)
        topic_names_low = {r["topic_name"].lower() for r in pdf_res["rows"]}
        for noise in ("subject", "unit", "chapter", "topic name", "difficulty", "est. minutes"):
            self.assertNotIn(noise, topic_names_low)

        with open(xlsx_path, "rb") as f:
            xlsx_res = syllabus_parser.parse_and_preview_syllabus(f.read(), "board_exam_syllabus.xlsx", "Boards")
        self.assertEqual(xlsx_res["summary"]["total_rows"], 7)

        with open(csv_path, "rb") as f:
            csv_res = syllabus_parser.parse_and_preview_syllabus(f.read(), "jee_competitive_syllabus.csv", "JEE")
        self.assertEqual(csv_res["summary"]["total_rows"], 10)

    def test_end_to_end_upload_confirm_lessons_analytics_flow(self):
        client = TestClient(app)
        headers = {
            "Authorization": "Bearer token_usr_demo_aarav_demo",
            "X-AI-API-Key": "AIzaSyHeaderForwardTest123"
        }
        future_date = (datetime.now() + timedelta(days=30)).strftime("%Y-%m-%d")

        # 1. Create temp exam
        ex_res = client.post(
            "/api/exams",
            json={"exam_name": "Pipeline QA Exam", "exam_category": "competitive", "exam_date": future_date},
            headers=headers
        )
        self.assertEqual(ex_res.status_code, 200, ex_res.text)
        exam_id = ex_res.json()["exam"]["id"]

        try:
            # 2. Upload PDF preview using Gemini header forwarding
            sample_pdf = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "sample_syllabi", "ssc_cgl_syllabus.pdf"))
            ai_json = json.dumps({
                "rows": [
                    {
                        "subject_name": "Quantitative Aptitude",
                        "unit_name": "Arithmetic",
                        "chapter_name": "Percentage & Ratio",
                        "topic_name": "Percentages and Direct Fractions",
                        "difficulty": "hard",
                        "estimated_minutes": 60,
                        "importance": "high",
                        "source_page": "Page 1"
                    }
                ]
            })
            with patch.object(syllabus_parser.ai_service, "call_llm", new=AsyncMock(return_value=ai_json)):
                with open(sample_pdf, "rb") as f:
                    up_res = client.post(
                        "/api/syllabus/upload-preview",
                        data={"exam_id": exam_id, "scope": "complete"},
                        files={"file": ("ssc_cgl_syllabus.pdf", f.read(), "application/pdf")},
                        headers=headers
                    )
            self.assertEqual(up_res.status_code, 200, up_res.text)
            preview = up_res.json()
            self.assertEqual(preview["analysis_source"], "live_ai")
            self.assertEqual(len(preview["rows"]), 1)

            # 3. Confirm import -> creates hierarchy + plan
            conf_res = client.post(
                "/api/syllabus/confirm-import",
                json={
                    "exam_id": exam_id,
                    "file_name": "ssc_cgl_syllabus.pdf",
                    "file_format": "pdf",
                    "rows": preview["rows"]
                },
                headers=headers
            )
            self.assertEqual(conf_res.status_code, 200, conf_res.text)
            self.assertEqual(conf_res.json()["summary"]["topics_created"], 1)

            # 4. Hierarchy + Lessons endpoint (verifying resolve_api_key bug fix!)
            h_res = client.get(f"/api/syllabus/hierarchy/{exam_id}", headers=headers)
            self.assertEqual(h_res.status_code, 200, h_res.text)
            topic_id = h_res.json()["subjects"][0]["units"][0]["chapters"][0]["topics"][0]["id"]

            less_res = client.get(f"/api/learning/topic/{topic_id}/lessons", headers=headers)
            self.assertEqual(less_res.status_code, 200, less_res.text)
            self.assertTrue(len(less_res.json()["lessons"]) >= 3)

            # 5. Adaptive study plan + Analytics verification
            plan_res = client.post(
                "/api/planner/adaptive-create",
                json={"exam_id": exam_id, "exam_date": future_date, "daily_study_hours": 3.0},
                headers=headers
            )
            self.assertEqual(plan_res.status_code, 200, plan_res.text)
            self.assertTrue(plan_res.json()["total_tasks"] >= 2)

            an_res = client.get(f"/api/analytics/{exam_id}", headers=headers)
            self.assertEqual(an_res.status_code, 200, an_res.text)
            an_data = an_res.json()
            self.assertIn("readiness_index", an_data)
            self.assertIn("test_stats", an_data)
            self.assertEqual(len(an_data["subjects"]), 1)
        finally:
            client.delete(f"/api/exams/{exam_id}", headers=headers)


if __name__ == "__main__":
    unittest.main()
