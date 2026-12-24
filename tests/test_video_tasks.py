import json
import os
import sys
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from fractions import Fraction
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fastapi.testclient import TestClient  # noqa: E402

from labguard.api import create_app  # noqa: E402
from labguard.db import connect  # noqa: E402
from labguard.video import iter_samples  # noqa: E402


@contextmanager
def mock_vision_service():
    captured = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            captured.append((self.path, dict(self.headers.items()), body))
            reply = {
                "model": body["model"],
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "observations": [
                                        {
                                            "risk_id": "R2",
                                            "state": "clear",
                                            "bbox": None,
                                            "reason": "未见可见烟雾线索。",
                                        }
                                    ]
                                },
                                ensure_ascii=False,
                            )
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 120, "completion_tokens": 24, "total_tokens": 144},
            }
            raw = json.dumps(reply).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/chat/completions", captured
        finally:
            server.shutdown()
            worker.join()


def make_mp4(path, timestamps):
    import av
    import numpy as np

    with av.open(str(path), "w") as container:
        stream = container.add_stream("mpeg4", rate=10)
        stream.width = 64
        stream.height = 48
        stream.pix_fmt = "yuv420p"
        stream.time_base = Fraction(1, 1000)
        stream.codec_context.time_base = Fraction(1, 1000)
        for i, pts in enumerate(timestamps):
            frame = av.VideoFrame.from_ndarray(
                np.full((48, 64, 3), 32 + i % 180, dtype=np.uint8), format="rgb24"
            )
            frame.pts = pts
            frame.time_base = Fraction(1, 1000)
            container.mux(stream.encode(frame))
        container.mux(stream.encode())
    return path.read_bytes()


def wait_for_task(client, task_id):
    until = time.monotonic() + 20
    while time.monotonic() < until:
        result = client.get(f"/analysis/tasks/{task_id}").json()
        if result["status"] in {"completed", "failed"}:
            return result
        time.sleep(0.05)
    raise AssertionError(f"Task {task_id} failed to finish within the test deadline")


class LocalVideoTasksTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.database = self.root / "course.sqlite3"

    def test_upload_uses_real_pts_and_completed_snapshot_survives_restart(self):
        clip = self.root / "variable.mp4"
        payload = make_mp4(clip, [0, 100, 550, 1125, 1700, 2080, 2400])
        self.assertEqual(
            [(item.frame_index, item.time_seconds) for item in iter_samples(clip)],
            [(0, 0.0), (3, 1.125), (5, 2.08)],
        )
        with mock_vision_service() as (endpoint, captured):
            env = {
                "LABGUARD_VISION_BACKEND": "deepseek",
                "DEEPSEEK_SDU_API_URL": endpoint,
                "DEEPSEEK_SDU_API_KEY": "test-sdu-key-not-secret",
                "DEEPSEEK_OFFICIAL_API_KEY": "",
                "DEEPSEEK_API_KEY": "",
                "DEEPSEEK_API_URL": "",
            }
            with patch.dict(os.environ, env):
                with TestClient(create_app(self.database)) as client:
                    video = client.post("/media/videos", content=payload, headers={"Content-Type": "video/mp4"})
                    self.assertEqual(video.status_code, 201, video.text)
                    media = video.json()
                    self.assertEqual(
                        client.get(media["preview_url"]).content[:8], b"\x89PNG\r\n\x1a\n"
                    )
                    partial = client.get(media["content_url"], headers={"Range": "bytes=0-15"})
                    self.assertEqual(partial.status_code, 206)
                    self.assertEqual(partial.content, payload[:16])
                    self.assertEqual(client.get(f"/media/images/{media['media_id']}").status_code, 404)
                    status = client.post(
                        "/analysis/tasks",
                        json={
                            "task_id": "variable-video",
                            "mode": "temporary_upload",
                            "media_type": "video",
                            "media_id": media["media_id"],
                            "temporary_rois": [{
                                "roi_type": "operation_area",
                                "polygon": [[0, 0], [1, 0], [1, 1], [0, 1]],
                            }],
                            "source_note": "Locally generated variable frame duration test",
                        },
                    )
                    self.assertEqual(status.status_code, 202, status.text)
                    task = wait_for_task(client, "variable-video")
                    self.assertEqual(task["status"], "completed", task)
                    self.assertEqual(task["progress_completed"], task["progress_total"])
                    self.assertEqual(task["progress_completed"], 3)
                    self.assertEqual(task["skipped_risks"], {"R3": ["safety_passage"]})
                    self.assertEqual([f["time_seconds"] for f in task["frames"]], [0, 1.125, 2.08])
                    self.assertEqual(task["frames"][0]["model"]["backend"], "deepseek_vision")
                    self.assertEqual(task["frames"][0]["model"]["provider"], "sdu")
                    self.assertEqual(task["frames"][0]["model"]["model"], "SDU-AI/DeepSeek-V4-Flash")
                    self.assertEqual(task["rule_version"], "deepseek-multimodal-vision/1.0")
                    self.assertEqual(len(captured), 3)
                    self.assertEqual(client.get(task["frames"][2]["preview_url"]).status_code, 200)
                    self.assertEqual(client.get("/analysis/tasks").json()[0]["task_id"], "variable-video")
                with TestClient(create_app(self.database)) as client:
                    self.assertEqual(client.get("/analysis/tasks/variable-video").json(), task)

    def test_rejects_large_long_and_invalid_uploads(self):
        long = make_mp4(self.root / "long.mp4", range(0, 61_000, 1_000))
        with TestClient(create_app(self.database, max_video_upload_bytes=len(long))) as client:
            for payload, expected in [
                (b"not an MP4", (422, "invalid_mp4")),
                (long, (413, "video_duration_limit")),
                (long + b"x", (413, "video_too_large")),
                (iter([long, b"x"]), (413, "video_too_large")),
            ]:
                result = client.post(
                    "/media/videos", content=payload, headers={"Content-Type": "video/mp4"}
                )
                self.assertEqual((result.status_code, result.json()["detail"]), expected)
            with connect(self.database) as connection:
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM media_asset").fetchone()[0], 0)
            self.assertEqual(list((self.root / "uploads/videos").iterdir()), [])

    def test_failed_task_can_retry_after_media_is_restored(self):
        clip = make_mp4(self.root / "original.mp4", [0, 100, 200])
        with mock_vision_service() as (endpoint, _):
            env = {
                "LABGUARD_VISION_BACKEND": "deepseek",
                "DEEPSEEK_SDU_API_URL": endpoint,
                "DEEPSEEK_SDU_API_KEY": "test-sdu-key-not-secret",
                "DEEPSEEK_OFFICIAL_API_KEY": "",
                "DEEPSEEK_API_KEY": "",
                "DEEPSEEK_API_URL": "",
            }
            with patch.dict(os.environ, env), TestClient(create_app(self.database)) as client:
                media = client.post("/media/videos", content=clip, headers={"Content-Type": "video/mp4"}).json()
                staged = self.root / media["media_path"]
                staged.write_bytes(b"bad")
                response = client.post(
                    "/analysis/tasks",
                    json={
                        "task_id": "retry-media", "mode": "no_roi", "media_type": "video",
                        "media_id": media["media_id"],
                    },
                )
                self.assertEqual(response.status_code, 202, response.text)
                task = wait_for_task(client, "retry-media")
                self.assertEqual((task["status"], task["error_code"]), ("failed", "media_integrity_mismatch"))
                self.assertFalse(task["frames"])
                staged.write_bytes(clip)
                self.assertEqual(client.post("/analysis/tasks/retry-media/run").status_code, 202)
                task = wait_for_task(client, "retry-media")
                self.assertEqual(task["status"], "completed", task)
                self.assertIsNone(task["error_code"])
                self.assertEqual(client.post("/analysis/tasks/retry-media/run").status_code, 409)
