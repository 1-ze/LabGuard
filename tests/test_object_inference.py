from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import hashlib
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402
from labguard.api import create_app  # noqa: E402
from labguard.detection import MODEL_SHA256  # noqa: E402
from labguard.object_inference import FixedModelWorker, ObjectInferenceError, ObjectRecord  # noqa: E402


def picture():
    stream = BytesIO()
    Image.new("RGB", (32, 24), "white").save(stream, format="PNG")
    return stream.getvalue()


def fake_output(data):
    with Image.open(BytesIO(data)) as image:
        width, height = image.size
    return {"width": width, "height": height, "inference_ms": 10.0, "detections": [],
            "status": "object_detection_completed", "risk_analysis_available": False,
            "risk_events": [], "warning": "unit fixture, not a model result",
            "model": {"model": "YOLOv10n COCO ONNX", "model_sha256": MODEL_SHA256,
                      "provider": "CPUExecutionProvider", "onnxruntime_version": "test-fixture",
                      "score_threshold": 0.25, "training_performed": False,
                      "image_data_sent_externally": False, "license": "AGPL-3.0"},
            "input_sha256": hashlib.sha256(data).hexdigest(), "input_transform": "rgb"}


class StubWorker:
    configured = True

    def __init__(self):
        self.calls = 0
        self.transform = lambda value: value

    def infer(self, data):
        self.calls += 1
        return self.transform(fake_output(data))


class ObjectAPITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.app = create_app(self.root / "service.sqlite3")
        self.worker = StubWorker()
        self.service = self.app.state.object_detection_service
        self.service.worker = self.worker
        self.context = TestClient(self.app, raise_server_exceptions=False)
        self.client = self.context.__enter__()
        uploaded = self.client.post("/media/images", content=picture(), headers={"Content-Type": "image/png"})
        self.assertEqual(uploaded.status_code, 201)
        self.media = uploaded.json()

    def tearDown(self):
        self.context.__exit__(None, None, None)
        self.temp.cleanup()

    def detect(self):
        return self.client.post("/objects/detect", json={"media_id": self.media["media_id"]})

    def test_saved_record_restores_and_does_not_complete_risk_task(self):
        self.client.post("/analysis/validate", json={"task_id": "still-pending", "mode": "no_roi",
            "media_type": "image", "media_id": self.media["media_id"]})
        response = self.detect()
        self.assertEqual(response.status_code, 201, response.text)
        record = response.json()
        self.assertEqual(record["input_sha256"], self.media["sha256"])
        self.assertEqual(record["detections"], [])
        self.assertFalse(record["risk_analysis_available"])
        self.assertEqual(response.headers["cache-control"], "no-store")
        restored = self.client.get("/objects/results/" + record["detection_id"])
        self.assertEqual(restored.json(), record)
        task = self.client.get("/analysis/tasks/still-pending").json()
        self.assertEqual(task["status"], "pending")
        self.assertFalse(task["analysis_available"])
        self.assertEqual(task["events"], [])
        self.assertFalse(self.client.get("/objects/capabilities").json()["risk_analysis_available"])
        self.assertFalse(self.client.get("/objects/capabilities").json()["video_upload"])

    def test_unknown_or_malformed_media_never_runs_worker(self):
        self.assertEqual(self.client.post("/objects/detect", json={"media_id": "f"*32}).status_code, 404)
        for value in ["../secret", "x"*32, "https://example.com/image.png"]:
            self.assertEqual(self.client.post("/objects/detect", json={"media_id": value}).status_code, 422)
        self.assertEqual(self.client.post("/objects/detect", json={"media_id": self.media["media_id"], "path": "C:/private"}).status_code, 422)
        self.assertEqual(self.worker.calls, 0)

    def test_tampered_media_rejected_before_inference(self):
        self.app.state.image_store.path_for(self.media["media_id"]).write_bytes(b"changed")
        self.assertEqual(self.detect().status_code, 409)
        self.assertEqual(self.worker.calls, 0)

    def test_worker_failure_does_not_save_and_releases_gate(self):
        with patch.object(self.worker, "infer", side_effect=ObjectInferenceError("object_inference_failed")):
            response = self.detect()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(list(self.service.store.directory.glob("*.json")), [])
        self.assertEqual(self.detect().status_code, 201)

    def test_timeout_is_explicit_not_empty_success(self):
        with patch.object(self.worker, "infer", side_effect=ObjectInferenceError("object_inference_timeout", 504)):
            response = self.detect()
        self.assertEqual(response.status_code, 504)
        self.assertEqual(response.json(), {"detail": "object_inference_timeout"})
        self.assertNotIn("detections", response.json())

    def test_output_mismatch_or_invalid_data_not_saved(self):
        def modified(**changes):
            return lambda value: {**value, **changes}
        broken = [modified(width=33), modified(input_sha256="0"*64),
                  modified(risk_analysis_available=True), modified(risk_events=[{"decision": "confirmed"}]),
                  modified(inference_ms=float("nan")), modified(unknown="not permitted"),
                  modified(detections=[{"object_id":"obj-001", "label":"phone", "coco_class_id":0,
                    "bbox":[0,0,1,1], "score":.9,"score_meaning":"fixture"}]),
                  modified(detections=[{"object_id":"obj-001", "label":"phone", "coco_class_id":67,
                    "bbox":[.5,0,.4,1], "score":.9,"score_meaning":"fixture"}])]
        for transform in broken:
            with self.subTest(transform=transform):
                self.worker.transform = transform
                response = self.detect()
                self.assertEqual(response.status_code, 502, response.text)
                self.assertEqual(list(self.service.store.directory.glob("*.json")), [])

    def test_concurrent_request_rejected_not_queued(self):
        started, release = threading.Event(), threading.Event()
        def blocked(data):
            started.set()
            self.assertTrue(release.wait(5))
            return fake_output(data)
        with patch.object(self.worker, "infer", side_effect=blocked):
            with ThreadPoolExecutor(max_workers=1) as pool:
                first = pool.submit(self.detect)
                try:
                    self.assertTrue(started.wait(5))
                    second = self.detect()
                    self.assertEqual(second.status_code, 429)
                    self.assertEqual(second.headers["retry-after"], "3")
                finally:
                    release.set()
                self.assertEqual(first.result().status_code, 201)

    def test_store_write_failure_not_reported_success(self):
        with patch.object(self.service.store, "save", side_effect=OSError("fixture")):
            self.assertEqual(self.detect().status_code, 503)
        self.assertEqual(self.detect().status_code, 201)

    def test_missing_or_corrupt_record_fails_closed(self):
        self.assertEqual(self.client.get("/objects/results/"+"f"*32).status_code, 404)
        result = self.detect().json()
        path = self.service.store.path_for(result["detection_id"])
        path.write_text("broken", encoding="utf-8")
        self.assertEqual(self.client.get("/objects/results/"+result["detection_id"]).status_code, 503)

    def test_restoring_result_rechecks_image_file(self):
        result = self.detect().json()
        self.app.state.image_store.path_for(self.media["media_id"]).write_bytes(b"changed")
        self.assertEqual(self.client.get("/objects/results/"+result["detection_id"]).status_code, 409)

    def test_records_immutable_and_scoped_to_database(self):
        record = ObjectRecord.model_validate(self.detect().json())
        before = self.service.store.path_for(record.detection_id).read_bytes()
        with self.assertRaises(FileExistsError):
            self.service.store.save(record)
        self.assertEqual(self.service.store.path_for(record.detection_id).read_bytes(), before)
        other = create_app(self.root / "other.sqlite3").state.object_detection_service
        self.assertNotEqual(self.service.store.directory, other.store.directory)
        with self.assertRaises(ObjectInferenceError):
            self.service.store.path_for("../any")

    def test_live_page_is_separate_and_local(self):
        response = self.client.get("/static/live-detection.html")
        self.assertEqual(response.status_code, 200)
        for text in ["检测分数不是准确率", "原风险任务仍为待执行", "不判断手机使用是否违规"]:
            self.assertIn(text, response.text)
        self.assertEqual(self.client.get("/static/live-detection.js").status_code, 200)
        self.assertTrue(self.client.get("/objects/capabilities").json()["configured"])


class WorkerTransportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.worker = FixedModelWorker(Path(self.temp.name), timeout_seconds=.1)
        for path in (self.worker.python, self.worker.script, self.worker.model):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"fixture path; never executed")

    def tearDown(self):
        self.temp.cleanup()

    def test_transport_uses_bytes_no_shell_or_secret_environment(self):
        with patch.dict("os.environ", {"SECRET_TEST_TOKEN": "do-not-pass"}), patch("labguard.object_inference.subprocess.run", return_value=SimpleNamespace(returncode=0, stdout=b"{}")) as call:
            self.assertEqual(self.worker.infer(b"image"), {})
        args, kwargs = call.call_args
        self.assertEqual(args[0][1], "-I")
        self.assertFalse(kwargs["shell"])
        self.assertEqual(kwargs["input"], b"image")
        self.assertNotIn("SECRET_TEST_TOKEN", kwargs["env"])

    def test_timeout_unavailable_failed_output(self):
        cases = [(subprocess.TimeoutExpired("fixture", .1), 504), (OSError("fixture"), 503)]
        for error, code in cases:
            with patch("labguard.object_inference.subprocess.run", side_effect=error):
                with self.assertRaises(ObjectInferenceError) as context:
                    self.worker.infer(b"image")
            self.assertEqual(context.exception.status_code, code)
        for process in [SimpleNamespace(returncode=1, stdout=b"{}"),
                        SimpleNamespace(returncode=0, stdout=b"not JSON"),
                        SimpleNamespace(returncode=0, stdout=b"x"*(128*1024+1))]:
            with patch("labguard.object_inference.subprocess.run", return_value=process):
                with self.assertRaises(ObjectInferenceError):
                    self.worker.infer(b"image")

    def test_missing_worker_not_started(self):
        self.worker.python.unlink()
        with patch("labguard.object_inference.subprocess.run") as call:
            with self.assertRaises(ObjectInferenceError):
                self.worker.infer(b"image")
        call.assert_not_called()


if __name__ == "__main__":
    unittest.main()
