import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from fastapi.testclient import TestClient  # noqa: E402
from test_media import png_bytes  # noqa: E402

from labguard.api import create_app  # noqa: E402
from labguard.db import SCHEMA_SQL, connect, initialize_database  # noqa: E402


class UploadFlowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.database = self.root / "test.sqlite3"
        self.context = TestClient(
            create_app(self.database, max_upload_bytes=1024), raise_server_exceptions=False
        )
        self.client = self.context.__enter__()

    def tearDown(self):
        self.context.__exit__(None, None, None)
        self.temp.cleanup()

    def upload(self):
        response = self.client.post(
            "/media/images", content=png_bytes(), headers={"Content-Type": "image/png"}
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_home_page_and_capabilities(self):
        home = self.client.get("/")
        self.assertEqual(home.status_code, 200)
        self.assertIn("新建分析", home.text)
        self.assertEqual(self.client.get("/static/app.js").status_code, 200)
        capabilities = self.client.get("/capabilities").json()
        self.assertTrue(capabilities["analysis_available"])
        self.assertTrue(capabilities["video_upload"])

    def test_upload_metadata_and_preview(self):
        media = self.upload()
        self.assertEqual(media["width"], 32)
        self.assertEqual(media["mime_type"], "image/png")
        self.assertNotIn(str(self.root), str(media))
        self.assertEqual(self.client.get(f"/media/images/{media['media_id']}").status_code, 200)
        preview = self.client.get(media["preview_url"])
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.headers["x-content-type-options"], "nosniff")
        self.assertEqual(preview.content[:8], b"\x89PNG\r\n\x1a\n")

    def test_fake_upload_leaves_no_files_or_records(self):
        response = self.client.post(
            "/media/images", content=b"fake", headers={"Content-Type": "image/png"}
        )
        self.assertEqual(response.status_code, 422)
        self.assertFalse((self.root / "uploads").exists())
        with connect(self.database) as connection:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM media_asset").fetchone()[0], 0
            )

    def test_unsupported_upload(self):
        response = self.client.post(
            "/media/images", content=b"video", headers={"Content-Type": "video/mp4"}
        )
        self.assertEqual(response.status_code, 415)

    def test_upload_size_limit(self):
        response = self.client.post(
            "/media/images", content=b"x" * 1025, headers={"Content-Type": "image/png"}
        )
        self.assertEqual(response.status_code, 413)

    def test_stream_size_limit_without_content_length(self):
        response = self.client.post(
            "/media/images",
            content=iter([b"x" * 600, b"x" * 600]),
            headers={"Content-Type": "image/png"},
        )
        self.assertEqual(response.status_code, 413)

    def test_database_failure_removes_new_file(self):
        with patch("labguard.api.create_media_asset", side_effect=RuntimeError("test failure")):
            response = self.client.post(
                "/media/images", content=png_bytes(), headers={"Content-Type": "image/png"}
            )
        self.assertEqual(response.status_code, 500)
        self.assertEqual(list((self.root / "uploads").iterdir()), [])

    def test_upload_temporary_roi_task_and_requery(self):
        media = self.upload()
        roi = {
            "roi_type": "operation_area",
            "polygon": [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]],
        }
        payload = {
            "task_id": "upload-task",
            "mode": "temporary_upload",
            "media_type": "image",
            "media_id": media["media_id"],
            "temporary_rois": [roi],
            "requested_risks": ["R1", "R3"],
        }
        response = self.client.post("/analysis/validate", json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["skipped_risks"], {"R3": ["safety_passage"]})
        self.assertFalse(response.json()["analysis_available"])
        task = self.client.get("/analysis/tasks/upload-task").json()
        self.assertEqual(task["roi_snapshot"], [roi])
        self.assertEqual(task["requested_risks"], ["R1", "R3"])
        self.assertEqual(task["skipped_risks"], {"R3": ["safety_passage"]})
        self.assertEqual(task["media_id"], media["media_id"])
        self.assertEqual(task["status"], "pending")
        self.assertEqual(task["events"], [])
        self.assertTrue(task["input_verified"])
        self.assertEqual(self.client.post("/analysis/validate", json=payload).status_code, 409)

    def test_no_roi_upload_task(self):
        media = self.upload()
        response = self.client.post(
            "/analysis/validate",
            json={
                "task_id": "no-roi",
                "mode": "no_roi",
                "media_type": "image",
                "media_id": media["media_id"],
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json()["skipped_risks"]), {"R1", "R3", "R4"})

    def test_unknown_media_and_type_mismatch(self):
        payload = {
            "task_id": "unknown",
            "mode": "no_roi",
            "media_type": "image",
            "media_id": "f" * 32,
        }
        self.assertEqual(self.client.post("/analysis/validate", json=payload).status_code, 404)
        payload["media_id"] = self.upload()["media_id"]
        payload["media_type"] = "video"
        self.assertEqual(self.client.post("/analysis/validate", json=payload).status_code, 422)

    def test_fixed_scene_snapshot_survives_new_version(self):
        media = self.upload()
        scene = self.client.post(
            "/scenes/calibrations",
            json={
                "scene_name": "test",
                "media_id": media["media_id"],
                "created_by": "tester",
                "rois": [
                    {"roi_type": "operation_area", "polygon": [[0.1, 0.1], [0.8, 0.1], [0.8, 0.8]]},
                    {"roi_type": "safety_passage", "polygon": [[0.1, 0.1], [0.8, 0.1], [0.8, 0.8]]},
                ],
            },
        ).json()
        scene_id = scene["scene_id"]
        original_roi = next(r for r in scene["rois"] if r["roi_type"] == "operation_area")
        roi = {
            "roi_id": "roi-v1",
            "created_by": "tester",
            "roi": {"roi_type": "operation_area", "polygon": [[0.1, 0.1], [0.8, 0.1], [0.8, 0.8]]},
        }
        payload = {
            "task_id": "fixed-task",
            "mode": "fixed_scene",
            "scene_id": scene_id,
            "scene_revision": scene["calibration_revision"],
            "scene_view_confirmed": True,
            "media_type": "image",
            "media_id": media["media_id"],
        }
        self.assertEqual(self.client.post("/analysis/validate", json=payload).status_code, 200)
        roi["roi_id"] = "roi-v2"
        self.client.post(f"/scenes/{scene_id}/rois", json=roi)
        snapshot = self.client.get("/analysis/tasks/fixed-task").json()["roi_snapshot"]
        self.assertEqual(snapshot[0]["roi_id"], original_roi["roi_id"])
        self.assertEqual(snapshot[0]["version"], 1)

    def test_fixed_scene_rejects_changed_aspect_ratio(self):
        media = self.upload()
        self.client.post(
            "/scenes",
            json={
                "scene_id": "square",
                "scene_name": "test",
                "reference_width": 32,
                "reference_height": 32,
            },
        )
        response = self.client.post(
            "/analysis/validate",
            json={
                "task_id": "mismatch",
                "mode": "fixed_scene",
                "scene_id": "square",
                "media_type": "image",
                "media_id": media["media_id"],
            },
        )
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["detail"], "scene_aspect_ratio_mismatch")


class MigrationTests(unittest.TestCase):
    def test_additive_migration_preserves_old_task(self):
        with tempfile.TemporaryDirectory() as folder:
            database = Path(folder) / "old.sqlite3"
            with connect(database) as connection:
                connection.executescript(SCHEMA_SQL)
                connection.execute(
                    "INSERT INTO analysis_task VALUES ('old','no_roi',NULL,'image','old.jpg',NULL,'pending','old-date')"
                )
            initialize_database(database)
            initialize_database(database)
            with connect(database) as connection:
                row = connection.execute(
                    "SELECT task_id, media_path, media_id FROM analysis_task"
                ).fetchone()
                self.assertEqual(tuple(row), ("old", "old.jpg", None))


if __name__ == "__main__":
    unittest.main()
