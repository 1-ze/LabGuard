import sys
import tempfile
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


class APITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from fastapi.testclient import TestClient
        except ImportError as error:
            raise unittest.SkipTest("FastAPI test dependencies are not installed") from error
        cls.TestClient = TestClient

    def setUp(self):
        from labguard.api import create_app

        self.temporary_directory = tempfile.TemporaryDirectory()
        database_path = Path(self.temporary_directory.name) / "api.sqlite3"
        self.client_context = self.TestClient(create_app(database_path))
        self.client = self.client_context.__enter__()

    def tearDown(self):
        self.client_context.__exit__(None, None, None)
        self.temporary_directory.cleanup()

    def test_health(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")

    def test_scene_roi_version_and_fixed_scene_validation(self):
        scene = {
            "scene_id": "scene-1",
            "scene_name": "Teaching chemistry laboratory",
            "camera_id": "camera-1",
            "reference_width": 1920,
            "reference_height": 1080,
        }
        self.assertEqual(self.client.post("/scenes", json=scene).status_code, 201)

        operation_roi = {
            "roi_id": "roi-operation-v1",
            "created_by": "tester",
            "roi": {
                "roi_type": "operation_area",
                "polygon": [[0.1, 0.5], [0.9, 0.5], [0.9, 0.9], [0.1, 0.9]],
            },
        }
        roi_response = self.client.post("/scenes/scene-1/rois", json=operation_roi)
        self.assertEqual(roi_response.status_code, 201)
        self.assertEqual(roi_response.json()["version"], 1)

        validation = self.client.post(
            "/analysis/validate",
            json={
                "task_id": "task-fixed-1",
                "mode": "fixed_scene",
                "scene_id": "scene-1",
                "media_type": "video",
                "media_path": "uploads/example.mp4",
            },
        )
        self.assertEqual(validation.status_code, 200)
        result = validation.json()
        self.assertEqual(result["roi_versions"], {"operation_area": 1})
        self.assertEqual(result["skipped_risks"], {"R3": ["safety_passage"]})

    def test_no_roi_validation_skips_spatial_risks_and_persists_task(self):
        validation = self.client.post(
            "/analysis/validate",
            json={
                "task_id": "task-no-roi-1",
                "mode": "no_roi",
                "media_type": "image",
                "media_path": "uploads/example.jpg",
            },
        )
        self.assertEqual(validation.status_code, 200)
        self.assertEqual(
            validation.json()["skipped_risks"],
            {
                "R1": ["operation_area"],
                "R3": ["safety_passage"],
                "R4": ["operation_area"],
            },
        )

        task = self.client.get("/analysis/tasks/task-no-roi-1")
        self.assertEqual(task.status_code, 200)
        self.assertEqual(task.json()["status"], "pending")

    def test_duplicate_scene_returns_conflict(self):
        scene = {
            "scene_id": "scene-duplicate",
            "scene_name": "Test",
            "reference_width": 640,
            "reference_height": 480,
        }
        self.assertEqual(self.client.post("/scenes", json=scene).status_code, 201)
        self.assertEqual(self.client.post("/scenes", json=scene).status_code, 409)


if __name__ == "__main__":
    unittest.main()

