"""Tests for end-to-end DeepSeek vision config, SDU->official fallback, and task integration."""

from __future__ import annotations

from collections import deque
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from fastapi.testclient import TestClient  # noqa: E402

import evaluate_local_risks  # noqa: E402
from labguard.ai_provider import ProviderSettings, request_advice  # noqa: E402
from labguard.api import create_app  # noqa: E402
from labguard.deepseek_vision import (  # noqa: E402
    OFFICIAL_DEFAULT_MODEL,
    OFFICIAL_DEFAULT_URL,
    SDU_DEFAULT_MODEL,
    SDU_DEFAULT_URL,
    DeepSeekVisionAnalyzer,
    load_vision_model_config,
    merge_vision_observations,
)
from labguard.detection import DetectionUnavailable  # noqa: E402


@contextmanager
def mock_endpoint(*responses):
    queue = deque(responses)
    captured = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            captured.append((self.path, dict(self.headers.items()), body))
            code, payload = queue.popleft() if queue else (503, {"error": "exhausted"})
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/chat/completions", captured
        finally:
            server.shutdown()
            thread.join()


def chat_json(content_obj, *, model="SDU-AI/DeepSeek-V4-Flash"):
    return 200, {
        "model": model,
        "choices": [
            {
                "message": {"content": json.dumps(content_obj, ensure_ascii=False)},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 100, "completion_tokens": 30, "total_tokens": 130},
    }


def png_bytes() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (64, 48), (180, 120, 90)).save(buf, format="PNG")
    return buf.getvalue()


def wait_task(client: TestClient, task_id: str) -> dict:
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        task = client.get(f"/analysis/tasks/{task_id}").json()
        if task["status"] in {"completed", "failed"}:
            return task
        time.sleep(0.05)
    raise AssertionError(f"Task {task_id} timed out")


class DeepSeekVisionConfigTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.rgb = np.full((48, 64, 3), 128, dtype=np.uint8)
        self.rois = [
            {"roi_type": "operation_area", "polygon": [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]]}
        ]
        clean_keys = {
            "LABGUARD_VISION_BACKEND": "",
            "DEEPSEEK_VISION_PROVIDERS": "",
            "DEEPSEEK_VISION_TIMEOUT_SECONDS": "",
            "DEEPSEEK_SDU_API_URL": "",
            "DEEPSEEK_SDU_MODEL": "",
            "DEEPSEEK_SDU_API_KEY": "",
            "DEEPSEEK_OFFICIAL_API_URL": "",
            "DEEPSEEK_OFFICIAL_MODEL": "",
            "DEEPSEEK_OFFICIAL_API_KEY": "",
            "LABGUARD_OFFICIAL_KEY": "",
            "DEEPSEEK_API_URL": "",
            "DEEPSEEK_MODEL": "",
            "DEEPSEEK_API_KEY": "",
        }
        self.enterContext(patch.dict(os.environ, clean_keys))

    def test_defaults_to_deepseek_sdu_then_official_and_fails_closed_without_keys(self):
        config = load_vision_model_config(self.root)
        self.assertEqual(config.backend, "deepseek")
        self.assertEqual(config.provider_order, ("sdu", "official"))
        self.assertEqual(config.targets, ())
        analyzer = DeepSeekVisionAnalyzer(config)
        with self.assertRaisesRegex(DetectionUnavailable, "deepseek_api_key_missing"):
            analyzer.analyze_frame(self.rgb, self.rois, requested_risks=["R1"])

    def test_dotenv_resolves_sdu_primary_and_official_fallback_in_order(self):
        (self.root / ".env").write_text(
            "\n".join([
                "LABGUARD_VISION_BACKEND=deepseek",
                "DEEPSEEK_VISION_PROVIDERS=sdu,official",
                "DEEPSEEK_SDU_API_KEY=sdu-dotenv-key",
                "DEEPSEEK_OFFICIAL_API_KEY=official-dotenv-key",
            ]),
            encoding="utf-8",
        )
        with patch.dict(os.environ, {}, clear=True):
            config = load_vision_model_config(self.root)
        self.assertEqual(config.backend, "deepseek")
        self.assertEqual([t.name for t in config.targets], ["sdu", "official"])
        self.assertEqual(config.targets[0].url, SDU_DEFAULT_URL)
        self.assertEqual(config.targets[0].model, SDU_DEFAULT_MODEL)
        self.assertEqual(config.targets[1].url, OFFICIAL_DEFAULT_URL)
        self.assertEqual(config.targets[1].model, OFFICIAL_DEFAULT_MODEL)

    def test_primary_sdu_success_skips_official(self):
        reply = {
            "observations": [
                {
                    "risk_id": "R1",
                    "state": "candidate",
                    "bbox": [0.2, 0.15, 0.6, 0.85],
                    "reason": "操作区内人员上身着深色普通衣物，未见浅色实验服。",
                }
            ]
        }
        with (
            mock_endpoint(chat_json(reply, model=SDU_DEFAULT_MODEL)) as (sdu_url, sdu_calls),
            mock_endpoint(chat_json(reply, model=OFFICIAL_DEFAULT_MODEL)) as (off_url, off_calls),
            patch.dict(os.environ, {
                "DEEPSEEK_SDU_API_URL": sdu_url,
                "DEEPSEEK_SDU_API_KEY": "sdu-key-12345678",
                "DEEPSEEK_OFFICIAL_API_URL": off_url,
                "DEEPSEEK_OFFICIAL_API_KEY": "off-key-87654321",
            }),
        ):
            analyzer = DeepSeekVisionAnalyzer.from_env(self.root)
            result = analyzer.analyze_frame(self.rgb, self.rois, requested_risks=["R1"])
            self.assertEqual(len(sdu_calls), 1)
            self.assertEqual(len(off_calls), 0)
            self.assertEqual(result["detections"], [])
            self.assertEqual(result["model"]["provider"], "sdu")
            self.assertEqual(result["model"]["model"], SDU_DEFAULT_MODEL)
            self.assertFalse(result["model"]["fallback_used"])
            self.assertEqual(result["model"]["attempted_providers"], ["sdu"])
            self.assertEqual(len(result["observations"]), 1)
            self.assertEqual(result["observations"][0]["state"], "candidate")
            self.assertEqual(result["observations"][0]["bbox"], [0.2, 0.15, 0.6, 0.85])
            # Verify multimodal image_url payload was actually sent.
            content = sdu_calls[0][2]["messages"][0]["content"]
            self.assertEqual(content[1]["type"], "image_url")
            self.assertTrue(content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,"))

    def test_sdu_failure_automatically_falls_back_to_official(self):
        off_reply = {
            "observations": [
                {
                    "risk_id": "R4",
                    "state": "candidate",
                    "bbox": [0.3, 0.35, 0.5, 0.6],
                    "reason": "操作区人员正手持手机。",
                }
            ]
        }
        with (
            mock_endpoint((503, {"error": "sdu overloaded"})) as (sdu_url, sdu_calls),
            mock_endpoint(chat_json(off_reply, model=OFFICIAL_DEFAULT_MODEL)) as (off_url, off_calls),
            patch.dict(os.environ, {
                "DEEPSEEK_SDU_API_URL": sdu_url,
                "DEEPSEEK_SDU_API_KEY": "sdu-key-12345678",
                "DEEPSEEK_OFFICIAL_API_URL": off_url,
                "DEEPSEEK_OFFICIAL_API_KEY": "off-key-87654321",
            }),
        ):
            analyzer = DeepSeekVisionAnalyzer.from_env(self.root)
            result = analyzer.analyze_frame(self.rgb, self.rois, requested_risks=["R4"])
            self.assertEqual(len(sdu_calls), 1)
            self.assertEqual(len(off_calls), 1)
            self.assertEqual(result["model"]["provider"], "official")
            self.assertEqual(result["model"]["model"], OFFICIAL_DEFAULT_MODEL)
            self.assertTrue(result["model"]["fallback_used"])
            self.assertEqual(result["model"]["attempted_providers"], ["sdu", "official"])
            self.assertEqual(result["model"]["fallback_errors"], {"sdu": "upstream_http_503"})
            self.assertEqual(result["observations"][0]["risk_id"], "R4")
            self.assertEqual(result["observations"][0]["state"], "candidate")

    def test_fatal_sdu_error_skips_sdu_on_subsequent_video_frames(self):
        off_reply = {"observations": []}
        with (
            mock_endpoint((401, {"error": "bad key"})) as (sdu_url, sdu_calls),
            mock_endpoint(
                chat_json(off_reply, model=OFFICIAL_DEFAULT_MODEL),
                chat_json(off_reply, model=OFFICIAL_DEFAULT_MODEL),
            ) as (off_url, off_calls),
            patch.dict(os.environ, {
                "DEEPSEEK_SDU_API_URL": sdu_url,
                "DEEPSEEK_SDU_API_KEY": "sdu-key-12345678",
                "DEEPSEEK_OFFICIAL_API_URL": off_url,
                "DEEPSEEK_OFFICIAL_API_KEY": "off-key-87654321",
            }),
        ):
            analyzer = DeepSeekVisionAnalyzer.from_env(self.root)
            first = analyzer.analyze_frame(self.rgb, self.rois, requested_risks=["R2"])
            second = analyzer.analyze_frame(self.rgb, self.rois, requested_risks=["R2"])
            self.assertEqual(len(sdu_calls), 1)
            self.assertEqual(len(off_calls), 2)
            self.assertTrue(first["model"]["fallback_used"])
            self.assertTrue(second["model"]["fallback_used"])
            self.assertEqual(second["model"]["provider"], "official")

    def test_both_providers_fail_raises_without_leaking_keys(self):
        sdu_key = "sdu-super-secret-token"
        off_key = "off-super-secret-token"
        with (
            mock_endpoint((500, {"error": sdu_key})) as (sdu_url, _),
            mock_endpoint((502, {"error": off_key})) as (off_url, _),
            patch.dict(os.environ, {
                "DEEPSEEK_SDU_API_URL": sdu_url,
                "DEEPSEEK_SDU_API_KEY": sdu_key,
                "DEEPSEEK_OFFICIAL_API_URL": off_url,
                "DEEPSEEK_OFFICIAL_API_KEY": off_key,
            }),
        ):
            analyzer = DeepSeekVisionAnalyzer.from_env(self.root)
            with self.assertRaises(DetectionUnavailable) as ctx:
                analyzer.analyze_frame(self.rgb, self.rois, requested_risks=["R2"])
            self.assertEqual(str(ctx.exception), "deepseek_vision_failed")
            self.assertNotIn(sdu_key, str(ctx.exception))
            self.assertNotIn(off_key, str(ctx.exception))

    def test_task_runner_fails_with_missing_key_and_succeeds_with_fallback(self):
        db = self.root / "app.sqlite3"
        with TestClient(create_app(db)) as client:
            media = client.post(
                "/media/images", content=png_bytes(), headers={"Content-Type": "image/png"}
            ).json()
            res = client.post("/analysis/tasks", json={
                "task_id": "missing-key-task",
                "mode": "no_roi",
                "media_type": "image",
                "media_id": media["media_id"],
            })
            self.assertEqual(res.status_code, 202)
            failed = wait_task(client, "missing-key-task")
            self.assertEqual(failed["status"], "failed")
            self.assertEqual(failed["error_code"], "deepseek_api_key_missing")

            off_reply = {
                "observations": [
                    {"risk_id": "R2", "state": "candidate", "bbox": [0.1, 0.2, 0.5, 0.6], "reason": "可见白色烟柱。"}
                ]
            }
            with (
                mock_endpoint((400, {"error": "vision not supported"})) as (sdu_url, _),
                mock_endpoint(chat_json(off_reply, model=OFFICIAL_DEFAULT_MODEL)) as (off_url, _),
                patch.dict(os.environ, {
                    "DEEPSEEK_SDU_API_URL": sdu_url,
                    "DEEPSEEK_SDU_API_KEY": "sdu-key-12345678",
                    "DEEPSEEK_OFFICIAL_API_URL": off_url,
                    "DEEPSEEK_OFFICIAL_API_KEY": "off-key-87654321",
                }),
            ):
                self.assertEqual(client.post("/analysis/tasks/missing-key-task/run").status_code, 202)
                completed = wait_task(client, "missing-key-task")
                self.assertEqual(completed["status"], "completed", completed)
                self.assertEqual(completed["frames"][0]["model"]["provider"], "official")
                self.assertTrue(completed["frames"][0]["model"]["fallback_used"])
                self.assertEqual(len(completed["events"]), 1)
                self.assertEqual(completed["events"][0]["risk_id"], "R2")
                self.assertEqual(completed["events"][0]["observation_state"], "candidate")

    def test_video_merge_and_evaluate_local_risks_predict_compatibility(self):
        img_path = self.root / "sample.png"
        img_path.write_bytes(png_bytes())
        case = {
            "id": "EV-TEST",
            "source_group": "SG-TEST",
            "sha256": "0" * 64,
            "media_type": "image",
            "risk_id": "R2",
            "rois": [],
            "expected": "positive",
            "split": "test",
            "domain": "test",
            "reference_box": [0.1, 0.2, 0.5, 0.6],
            "reference_seconds": None,
        }
        reply = {
            "observations": [
                {"risk_id": "R2", "state": "candidate", "bbox": [0.12, 0.22, 0.48, 0.58], "reason": "可见烟雾。"}
            ]
        }
        with (
            mock_endpoint(chat_json(reply, model=SDU_DEFAULT_MODEL)) as (sdu_url, _),
            patch.dict(os.environ, {"DEEPSEEK_SDU_API_URL": sdu_url, "DEEPSEEK_SDU_API_KEY": "sdu-key-12345678"}),
        ):
            analyzer = DeepSeekVisionAnalyzer.from_env(self.root)
            pred = evaluate_local_risks.predict(case, img_path, analyzer)
            scored = evaluate_local_risks.compare(case, pred)
            self.assertEqual(scored["outcome"], "TP")

        # Video temporal persistence merge test (3 frames over 2.0s -> suspected)
        frames = [
            {
                "frame_id": f"F000{i + 1}",
                "frame_index": i * 25,
                "time_seconds": float(i),
                "observations": [
                    {
                        "risk_id": "R4",
                        "state": "candidate",
                        "bbox": [0.2, 0.2, 0.4, 0.5],
                        "object_ids": [],
                        "reason": "手持手机。",
                        "metrics": {"relation": "deepseek_multimodal_cue"},
                    }
                ],
            }
            for i in range(3)
        ]
        events = merge_vision_observations(frames, media_type="video", sample_hz=1.0)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["decision"], "suspected")
        self.assertEqual(events[0]["observed_seconds"], 2.0)

    def test_text_ai_provider_also_falls_back_from_sdu_to_official(self):
        advice = {
            "summary": "请人工核查证据 E001。",
            "evidence_ids": ["E001"],
            "reference_ids": ["B005"],
            "uncertainties": ["需排除蒸汽干扰"],
            "suggested_checks": ["核对相邻时间点"],
        }
        context = {"evidence": [{"id": "E001"}], "references": [{"id": "B005"}]}
        with (
            mock_endpoint((503, {"error": "sdu down"})) as (sdu_url, sdu_calls),
            mock_endpoint(chat_json(advice, model=OFFICIAL_DEFAULT_MODEL)) as (off_url, off_calls),
            patch.dict(os.environ, {
                "DEEPSEEK_SDU_API_URL": sdu_url,
                "DEEPSEEK_SDU_API_KEY": "sdu-key-12345678",
                "DEEPSEEK_OFFICIAL_API_URL": off_url,
                "DEEPSEEK_OFFICIAL_API_KEY": "off-key-87654321",
            }),
        ):
            settings = ProviderSettings.from_env()
            self.assertIsNotNone(settings)
            assert settings is not None
            self.assertEqual(settings.model, SDU_DEFAULT_MODEL)
            self.assertEqual(len(settings.fallbacks), 1)
            result = request_advice(settings, context)
            self.assertEqual(result.summary, advice["summary"])
            self.assertEqual(len(sdu_calls), 1)
            self.assertEqual(len(off_calls), 1)


if __name__ == "__main__":
    unittest.main()
