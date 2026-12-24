import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from fastapi.testclient import TestClient
from test_media import png_bytes

from labguard.api import create_app
from labguard.db import add_roi_version, connect


def regions(offset=0):
    return [
        {
            "roi_type": "operation_area",
            "polygon": [[0.1 + offset, 0.1], [0.5 + offset, 0.1], [0.5 + offset, 0.8]],
        },
        {"roi_type": "safety_passage", "polygon": [[0.6, 0.1], [0.9, 0.1], [0.9, 0.8]]},
    ]


class CalibrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.database = Path(self.temp.name) / "calibration.sqlite3"
        self.context = TestClient(create_app(self.database), raise_server_exceptions=False)
        self.client = self.context.__enter__()
        self.media = self.upload()

    def tearDown(self):
        self.context.__exit__(None, None, None)
        self.temp.cleanup()

    def upload(self, size=(32, 24)):
        response = self.client.post(
            "/media/images", content=png_bytes(size), headers={"Content-Type": "image/png"}
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def create(self):
        response = self.client.post(
            "/scenes/calibrations",
            json={
                "scene_name": "QA camera",
                "camera_id": "qa-01",
                "media_id": self.media["media_id"],
                "created_by": "tester",
                "rois": regions(),
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def task(self, scene, **overrides):
        return {
            "task_id": "fixed-task",
            "mode": "fixed_scene",
            "scene_id": scene["scene_id"],
            "scene_revision": scene["calibration_revision"],
            "scene_view_confirmed": True,
            "media_type": "image",
            "media_id": self.media["media_id"],
            **overrides,
        }

    def update(self, scene, **overrides):
        return self.client.put(
            f"/scenes/{scene['scene_id']}/calibration",
            json={
                "expected_revision": scene["calibration_revision"],
                "media_id": self.media["media_id"],
                "created_by": "tester",
                "rois": regions(0.02),
                **overrides,
            },
        )

    def test_create_reference_and_both_regions(self):
        scene = self.create()
        self.assertEqual(scene["calibration_revision"], 1)
        self.assertEqual(scene["calibration_status"], "valid")
        self.assertEqual(scene["reference_media_id"], self.media["media_id"])
        self.assertEqual(
            {r["roi_type"] for r in scene["rois"]}, {"operation_area", "safety_passage"}
        )
        self.assertEqual(self.client.get(f"/scenes/{scene['scene_id']}/calibration").json(), scene)

    def test_reject_missing_or_duplicate_region_without_creating_scene(self):
        for rois in [regions()[:1], [regions()[0], regions()[0]]]:
            response = self.client.post(
                "/scenes/calibrations",
                json={
                    "scene_name": "test",
                    "media_id": self.media["media_id"],
                    "created_by": "tester",
                    "rois": rois,
                },
            )
            self.assertEqual(response.status_code, 422)
        self.assertEqual(self.client.get("/scenes").json(), [])

    def test_blank_name_and_creator_rejected(self):
        for fields in [{"scene_name": "   "}, {"created_by": "   "}]:
            response = self.client.post(
                "/scenes/calibrations",
                json={
                    "scene_name": "test",
                    "media_id": self.media["media_id"],
                    "created_by": "tester",
                    "rois": regions(),
                    **fields,
                },
            )
            self.assertEqual(response.status_code, 422)

    def test_unregistered_reference_creates_nothing(self):
        response = self.client.post(
            "/scenes/calibrations",
            json={
                "scene_name": "test",
                "media_id": "f" * 32,
                "created_by": "tester",
                "rois": regions(),
            },
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.client.get("/scenes").json(), [])

    def test_second_roi_failure_rolls_back_new_scene(self):
        calls = 0

        def fail_second(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise RuntimeError("test-only failure")
            return add_roi_version(*args, **kwargs)

        with patch("labguard.api.add_roi_version", side_effect=fail_second):
            response = self.client.post(
                "/scenes/calibrations",
                json={
                    "scene_name": "test",
                    "media_id": self.media["media_id"],
                    "created_by": "tester",
                    "rois": regions(),
                },
            )
        self.assertEqual(response.status_code, 500)
        self.assertEqual(self.client.get("/scenes").json(), [])
        with connect(self.database) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM roi").fetchone()[0], 0)

    def test_atomic_update_failure_preserves_entire_calibration(self):
        scene = self.create()
        calls = 0

        def fail_second(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise RuntimeError("test-only failure")
            return add_roi_version(*args, **kwargs)

        with patch("labguard.api.add_roi_version", side_effect=fail_second):
            self.assertEqual(self.update(scene).status_code, 500)
        self.assertEqual(self.client.get(f"/scenes/{scene['scene_id']}/calibration").json(), scene)

    def test_fixed_task_requires_view_confirmation(self):
        scene = self.create()
        response = self.client.post(
            "/analysis/validate", json=self.task(scene, scene_view_confirmed=False)
        )
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["detail"], "scene_view_confirmation_required")
        self.assertEqual(self.client.get("/analysis/tasks/fixed-task").status_code, 404)

    def test_fixed_task_records_revision_reference_and_snapshot(self):
        scene = self.create()
        response = self.client.post("/analysis/validate", json=self.task(scene))
        self.assertEqual(response.status_code, 200, response.text)
        task = self.client.get("/analysis/tasks/fixed-task").json()
        self.assertEqual(task["scene_revision"], 1)
        self.assertEqual(task["scene_reference_media_id"], self.media["media_id"])
        self.assertEqual(task["roi_snapshot"], scene["rois"])
        self.assertEqual(task["status"], "pending")
        self.assertFalse(task["analysis_available"])

    def test_recalibration_preserves_old_task(self):
        scene = self.create()
        self.client.post("/analysis/validate", json=self.task(scene))
        before = self.client.get("/analysis/tasks/fixed-task").json()
        new_media = self.upload((64, 48))
        response = self.update(scene, media_id=new_media["media_id"])
        self.assertEqual(response.status_code, 200, response.text)
        updated = response.json()
        self.assertEqual(updated["calibration_revision"], 2)
        self.assertEqual(updated["reference_width"], 64)
        self.assertTrue(all(r["version"] == 2 for r in updated["rois"]))
        self.assertEqual(self.client.get("/analysis/tasks/fixed-task").json(), before)

    def test_stale_task_and_update_are_rejected(self):
        scene = self.create()
        self.assertEqual(self.update(scene).status_code, 200)
        self.assertEqual(self.update(scene).status_code, 409)
        self.assertEqual(
            self.client.post("/analysis/validate", json=self.task(scene)).status_code, 409
        )

    def test_concurrent_update_only_one_wins(self):
        scene = self.create()
        with ThreadPoolExecutor(max_workers=2) as executor:
            statuses = list(executor.map(lambda _: self.update(scene).status_code, range(2)))
        self.assertEqual(sorted(statuses), [200, 409])
        current = self.client.get(f"/scenes/{scene['scene_id']}/calibration").json()
        self.assertEqual(current["calibration_revision"], 2)
        self.assertTrue(all(r["version"] == 2 for r in current["rois"]))

    def test_invalidation_blocks_reuse_and_recalibration_restores_it(self):
        scene = self.create()
        self.client.post("/analysis/validate", json=self.task(scene))
        old = self.client.get("/analysis/tasks/fixed-task").json()
        invalid = self.client.post(
            f"/scenes/{scene['scene_id']}/invalidate",
            json={"expected_revision": 1, "reason": "camera moved"},
        )
        self.assertEqual(invalid.status_code, 200)
        self.assertEqual(invalid.json()["calibration_status"], "invalid")
        response = self.client.post(
            "/analysis/validate", json=self.task(invalid.json(), task_id="blocked")
        )
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["detail"], "scene_calibration_invalid")
        fixed = self.update(invalid.json())
        self.assertEqual(fixed.status_code, 200, fixed.text)
        self.assertEqual(fixed.json()["calibration_revision"], 3)
        self.assertEqual(
            self.client.post(
                "/analysis/validate", json=self.task(fixed.json(), task_id="restored")
            ).status_code,
            200,
        )
        self.assertEqual(self.client.get("/analysis/tasks/fixed-task").json(), old)

    def test_legacy_single_region_update_invalidates_calibration(self):
        scene = self.create()
        response = self.client.post(
            f"/scenes/{scene['scene_id']}/rois",
            json={"roi_id": "manual", "created_by": "tester", "roi": regions(0.03)[0]},
        )
        self.assertEqual(response.status_code, 201)
        current = self.client.get(f"/scenes/{scene['scene_id']}/calibration").json()
        self.assertEqual(current["calibration_status"], "invalid")
        self.assertEqual(current["calibration_revision"], 2)

    def test_legacy_scene_requires_calibration_for_uploaded_media(self):
        self.client.post(
            "/scenes",
            json={
                "scene_id": "legacy",
                "scene_name": "old",
                "reference_width": 32,
                "reference_height": 24,
            },
        )
        response = self.client.post(
            "/analysis/validate",
            json={
                "task_id": "legacy-task",
                "mode": "fixed_scene",
                "scene_id": "legacy",
                "media_id": self.media["media_id"],
                "media_type": "image",
                "scene_revision": 0,
                "scene_view_confirmed": True,
            },
        )
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["detail"], "scene_calibration_required")


if __name__ == "__main__":
    unittest.main()
