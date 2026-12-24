import hashlib
import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from labguard.ai_evidence import build_ai_context, validate_ai_advice
from labguard.clue_report import review_references
from labguard.db import connect, create_analysis_task, initialize_database
from labguard.media import ImageStore
from labguard.task_records import initialize_task_records, register_task_record_routes


class TaskRecordTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"DEEPSEEK_API_KEY": "", "DEEPSEEK_API_URL": ""}))
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        db = Path(directory.name) / "test.sqlite3"
        initialize_database(db)
        with connect(db) as connection:
            initialize_task_records(connection)
            create_analysis_task(
                connection, task_id="report-test", mode="no_roi", scene_id=None,
                media_type="image", media_path="",
            )
        store = ImageStore(db.parent / "uploads")
        self.media_id = "a" * 32
        self.image = store.path_for(self.media_id)
        self.image.parent.mkdir()
        raw = BytesIO()
        Image.new("RGB", (80, 60), color="#5599bb").save(raw, "PNG")
        self.image.write_bytes(raw.getvalue())
        self.task = {
            "task_id": "report-test", "media_type": "image", "status": "completed",
            "media_path": "private-name.png", "roi_snapshot": [],
            "frames": [{"frame_id": "F001", "media_id": self.media_id,
                        "sha256": hashlib.sha256(raw.getvalue()).hexdigest(), "time_seconds": 0,
                        "detections": [], "observations": []}],
            "events": [{
                "event_id": "E001", "risk_id": "R4", "observation_state": "uncertain",
                "relation": None, "reason": "需要核对手机与人员关系", "observation_count": 1,
                "start_seconds": None, "end_seconds": None, "evidence_ids": ["F001"],
            }],
        }
        app = FastAPI()
        register_task_record_routes(app, db, store, lambda _: self.task)
        self.client = TestClient(app)
        self.prefix = "/analysis/tasks/report-test"
        self.update = {"revision": 0, "reviewer": "课程复核",
                       "notes": "<script>需要查看操作前后</script>", "source_note": "原图测试",
                       "decisions": {"E001": {"decision": "uncertain", "notes": "看不清"}}}

    def test_review_revision_and_report_snapshot(self):
        review_url = self.prefix + "/review"
        self.assertEqual(self.client.get(review_url).json()["revision"], 0)
        invalid = {**self.update, "decisions": {"E009": {"decision": "excluded"}}}
        self.assertEqual(self.client.put(review_url, json=invalid).status_code, 422)
        saved = self.client.put(review_url, json=self.update)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()["revision"], 1)
        self.assertEqual(self.client.put(review_url, json=self.update).status_code, 409)
        self.assertEqual(self.client.get(review_url).json(), saved.json())

        report = self.client.get(self.prefix + "/report.html?inline=true")
        self.assertEqual(report.status_code, 200, report.text)
        self.assertIn("inline", report.headers["content-disposition"])
        self.assertIn("data:image/jpeg;base64,", report.text)
        self.assertIn("&lt;script&gt;", report.text)
        self.assertNotIn("<script>", report.text)
        snapshot = self.client.get(self.prefix + "/report.json").json()
        self.assertEqual(snapshot["task"]["events"], self.task["events"])
        self.assertEqual(snapshot["review"]["source_note"], "原图测试")
        self.assertEqual(snapshot["ai_review"]["status"], "not_configured")
        pdf = self.client.get(self.prefix + "/report.pdf")
        self.assertEqual(pdf.status_code, 200)
        self.assertTrue(pdf.content.startswith(b"%PDF-"))

    def test_report_rejects_changed_evidence(self):
        self.image.write_bytes(b"changed")
        report = self.client.get(self.prefix + "/report.html")
        self.assertEqual(report.status_code, 409)
        self.assertEqual(report.json()["detail"], "report_frame_integrity_mismatch")

    def test_future_context_contains_only_allowed_fields_and_ids(self):
        context = build_ai_context(self.task, review_references())
        self.assertNotIn("private-name.png", json.dumps(context))
        self.assertNotIn(self.media_id, json.dumps(context))
        self.assertEqual(context["references"], [])
        advice = {"summary": "请人工核查", "evidence_ids": ["E001"], "reference_ids": [],
                  "uncertainties": [], "suggested_checks": ["对照作业要求"]}
        self.assertEqual(validate_ai_advice(json.dumps(advice), context).evidence_ids, ["E001"])
        advice["reference_ids"] = ["B002"]
        with self.assertRaisesRegex(ValueError, "unknown_or_duplicate"):
            validate_ai_advice(json.dumps(advice), context)
