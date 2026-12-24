import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from fastapi.testclient import TestClient  # noqa: E402
from labguard.api import create_app  # noqa: E402
from labguard.detection import MODEL_SHA256  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src/labguard/static"


class ModelPilotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads((ROOT / "data/reference/model_pilot_20261021/results.json").read_text(encoding="utf-8"))

    def test_actual_batch_and_capabilities_not_overclaimed(self):
        self.assertEqual(len(self.data["records"]), 22)
        self.assertEqual(self.data["model"]["model_sha256"], MODEL_SHA256)
        self.assertFalse(self.data["formal_evaluation_performed"])
        self.assertFalse(self.data["model"]["training_performed"])
        self.assertFalse(self.data["model"]["image_data_sent_externally"])
        for record in self.data["records"]:
            self.assertEqual(record["risk_events"], [])
            self.assertFalse(record["risk_analysis_available"])
            self.assertIsNone(record["split"])
            for detection in record["detections"]:
                self.assertIn(detection["label"], {"person", "phone"})
                self.assertTrue(all(0 <= x <= 1 for x in detection["bbox"]))
                self.assertLessEqual(detection["score"], 1)

    def test_video_is_one_source_not_seven_events(self):
        frames = [r for r in self.data["records"] if r["source_kind"] == "licensed_video_frame"]
        self.assertEqual(len(frames), 7)
        self.assertEqual(len({r["source_group"] for r in frames}), 1)
        self.assertEqual(self.data["video"]["decoded_frames"], 165)
        self.assertEqual(self.data["video"]["header_estimated_frames"], 167)
        times = [r["time_seconds_approx"] for r in frames]
        self.assertEqual(times, sorted(set(times)))
        self.assertLess(times[-1], self.data["video"]["duration_seconds_approx"])

    def test_published_media_hashes_match(self):
        for r in self.data["records"]:
            self.assertEqual(hashlib.sha256((STATIC / r["image_url"]).read_bytes()).hexdigest(), r["image_sha256"])
        self.assertEqual(hashlib.sha256((STATIC / "model-v001.webm").read_bytes()).hexdigest(), self.data["video"]["sha256"])

    def test_page_has_only_local_runtime_assets(self):
        class Assets(HTMLParser):
            def __init__(self):
                super().__init__()
                self.assets, self.ids = [], []

            def handle_starttag(self, tag, attrs):
                attrs = dict(attrs)
                if "id" in attrs:
                    self.ids.append(attrs["id"])
                if tag == "script":
                    self.assets.append(attrs["src"])
                if tag == "link" and attrs.get("rel") == "stylesheet":
                    self.assets.append(attrs["href"])
        p = Assets()
        p.feed((STATIC / "model-pilot.html").read_text(encoding="utf-8"))
        self.assertEqual(len(p.assets), 4)
        self.assertEqual(len(p.ids), len(set(p.ids)))
        for asset in p.assets:
            self.assertNotIn("://", asset)
            self.assertTrue((STATIC / asset).is_file())

    def test_video_range_and_old_tasks_still_not_risk_inference(self):
        with tempfile.TemporaryDirectory() as temp:
            with TestClient(create_app(Path(temp) / "test.sqlite3")) as client:
                page = client.get("/static/model-pilot.html")
                self.assertEqual(page.status_code, 200)
                self.assertIn("不是网页实时识别", page.text)
                response = client.get("/static/model-v001.webm", headers={"Range": "bytes=0-63"})
                self.assertEqual(response.status_code, 206)
                self.assertEqual(len(response.content), 64)
                self.assertEqual(client.get("/analysis/tasks").json(), [])
        code = (STATIC / "model-pilot.js").read_text(encoding="utf-8")
        for forbidden in ("fetch(", "innerHTML", "/analysis/", "localStorage"):
            self.assertNotIn(forbidden, code)


if __name__ == "__main__":
    unittest.main()
