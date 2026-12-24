"""Persistent local analysis queue and immutable completed result snapshots."""
from __future__ import annotations

import hashlib
from io import BytesIO
import json
import logging
import math
from pathlib import Path
import sqlite3
import threading

from PIL import Image

from .db import connect, create_media_asset, get_media_asset, utc_now
from .deepseek_vision import (
    VISION_RULES,
    VISION_RULE_VERSION,
    DeepSeekVisionAnalyzer,
    load_vision_model_config,
    merge_vision_observations,
)
from .detection import DetectionUnavailable, LocalObjectDetector
from .media import ImageStore, MediaValidationError, prepare_rgb_frame
from .object_inference import ObjectInferenceError, verified_media_bytes
from .roi import ROIType, missing_required_rois
from .video import SAMPLE_HZ, VideoSample, VideoStore, iter_samples
from .video_endpoints import video_metadata

LOGGER = logging.getLogger(__name__)
MODEL_PATH = Path(__file__).resolve().parents[2] / "models/yolov10n_onnx/yolov10n.onnx"
VISION_ERROR_CODES = frozenset({
    "deepseek_api_key_missing",
    "deepseek_vision_failed",
    "invalid_api_key",
    "invalid_api_url",
    "invalid_vision_backend",
    "invalid_vision_provider",
    "invalid_vision_timeout",
})


def get_task_media(connection: sqlite3.Connection, media_id: str) -> dict | None:
    row = get_media_asset(connection, media_id)
    if row is None:
        return None
    if row["media_type"] == "video":
        return video_metadata(connection, media_id)
    return {**dict(row), "preview_url": f"/media/images/{media_id}/content"}


def _video_integrity(media: dict, path: Path) -> None:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as source:
        if path.stat().st_size != media["byte_size"]:
            raise MediaValidationError("media_integrity_mismatch", 409)
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            size += len(chunk)
            if size > media["byte_size"]:
                raise MediaValidationError("media_integrity_mismatch", 409)
            digest.update(chunk)
    if size != media["byte_size"] or digest.hexdigest() != media["sha256"]:
        raise MediaValidationError("media_integrity_mismatch", 409)


def _image_sample(data: bytes) -> tuple[VideoSample, str]:
    import numpy as np

    with Image.open(BytesIO(data), formats=["PNG"]) as source:
        if "A" in source.getbands():
            rgba = source.convert("RGBA")
            white = Image.new("RGBA", rgba.size, "white")
            pixels = Image.alpha_composite(white, rgba).convert("RGB")
            transform = "alpha_on_white"
        else:
            pixels = source.convert("RGB")
            transform = "rgb"
        return VideoSample(0, 0.0, np.array(pixels)), transform


class TaskRunner:
    def __init__(self, database: Path, image_store: ImageStore, video_store: VideoStore):
        self.database = database
        self.image_store = image_store
        self.video_store = video_store
        self.detector: LocalObjectDetector | None = None
        self._wake = threading.Event()
        self._stopping = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        with connect(self.database) as connection:
            connection.execute(
                """UPDATE analysis_task SET status='failed', error_code='analysis_interrupted',
                   run_requested_at=NULL, updated_at=? WHERE status='running'""",
                (utc_now(),),
            )
        self._stopping.clear()
        self._thread = threading.Thread(target=self._work, name="labguard-local-analysis", daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._stopping.set()
        self.notify()
        if self._thread is not None:
            self._thread.join()
            self._thread = None

    def notify(self) -> None:
        self._wake.set()

    def _claim(self) -> dict | None:
        with connect(self.database) as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """SELECT * FROM analysis_task WHERE status='pending' AND run_requested_at IS NOT NULL
                   ORDER BY run_requested_at, task_id LIMIT 1"""
            ).fetchone()
            if row is None:
                return None
            connection.execute(
                "UPDATE analysis_task SET status='running', updated_at=? WHERE task_id=?",
                (utc_now(), row["task_id"]),
            )
            return dict(row)

    def _work(self) -> None:
        while not self._stopping.is_set():
            self._wake.clear()
            try:
                task = self._claim()
                if task is not None:
                    self._process(task)
                    continue
            except sqlite3.Error:
                LOGGER.exception("Local analysis queue unavailable")
            self._wake.wait(1)

    def _process(self, task: dict) -> None:
        saved_frames: list[dict] = []
        task_id = task["task_id"]
        try:
            result = self._analyze(task, saved_frames)
            with connect(self.database) as connection:
                for frame in saved_frames:
                    create_media_asset(connection, **frame)
                connection.execute(
                    """UPDATE analysis_task SET status='completed', error_code=NULL,
                       progress_total=?, result_json=?, run_requested_at=NULL, updated_at=?
                       WHERE task_id=?""",
                    (
                        len(result["frames"]),
                        json.dumps(result, ensure_ascii=False, allow_nan=False),
                        utc_now(),
                        task_id,
                    ),
                )
            return
        except (MediaValidationError, ObjectInferenceError) as error:
            code = error.code
        except (DetectionUnavailable, ImportError) as error:
            LOGGER.warning("Vision detector unavailable for task %r: %s", task_id, error)
            error_code = str(error)
            code = error_code if error_code in VISION_ERROR_CODES else "object_runtime_unavailable"
        except FileNotFoundError:
            code = "media_file_missing"
        except Exception:
            LOGGER.exception("Local analysis failed for task %r", task_id)
            code = "local_analysis_failed"
        for frame in saved_frames:
            try:
                self.image_store.path_for(frame["media_id"]).unlink(missing_ok=True)
            except OSError:
                LOGGER.warning("Could not remove incomplete evidence for task %r", task_id)
        with connect(self.database) as connection:
            connection.execute(
                """UPDATE analysis_task SET status='failed', error_code=?, run_requested_at=NULL,
                   updated_at=? WHERE task_id=?""",
                (code, utc_now(), task_id),
            )

    def _analyze(self, task: dict, saved_frames: list[dict]) -> dict:
        from .risk_candidates import RULES, RULE_VERSION, inspect_frame, merge_observations

        with connect(self.database) as connection:
            media = get_task_media(connection, task["media_id"])
        if media is None:
            raise MediaValidationError("media_not_found", 404)
        video = media["media_type"] == "video"
        if video:
            path = self.video_store.path_for(media["media_id"])
            _video_integrity(media, path)
            samples = iter_samples(path)
            target = math.ceil(media["duration_seconds"] * SAMPLE_HZ)
            transform = "rgb"
        else:
            path = self.image_store.path_for(media["media_id"])
            still, transform = _image_sample(verified_media_bytes(media, path))
            samples = iter([still])
            target = 1
        rois = json.loads(task["roi_snapshot_json"] or "[]")
        present = {ROIType(roi["roi_type"]) for roi in rois}
        risks = [
            risk for risk in json.loads(task["requested_risks_json"] or "[]")
            if not missing_required_rois(risk, present)
        ]
        vision_config = load_vision_model_config()
        use_deepseek = vision_config.backend == "deepseek"
        analyzer = DeepSeekVisionAnalyzer(vision_config) if use_deepseek else None
        if use_deepseek and risks and not vision_config.targets:
            raise DetectionUnavailable("deepseek_api_key_missing")
        if not use_deepseek and self.detector is None:
            self.detector = LocalObjectDetector(MODEL_PATH)
        frames = []
        for sample in samples:
            height, width = sample.rgb.shape[:2]
            if (width, height) != (media["width"], media["height"]):
                raise MediaValidationError("video_frame_dimensions_changed")
            if use_deepseek:
                assert analyzer is not None
                output = analyzer.analyze_frame(sample.rgb, rois, requested_risks=risks)
                observations = output["observations"]
                frame_model = output["model"]
            else:
                assert self.detector is not None
                output = self.detector.detect_rgb(sample.rgb, include_obstacles="R3" in risks)
                observations = inspect_frame(sample.rgb, output["detections"], rois, requested_risks=risks)
                frame_model = self.detector.metadata
            if video:
                image = prepare_rgb_frame(sample.rgb)
                image_id, _ = self.image_store.save(image)
                evidence = {
                    "media_id": image_id,
                    "media_path": f"uploads/{image_id}.png",
                    "media_type": "image",
                    "mime_type": "image/png",
                    "width": image.width,
                    "height": image.height,
                    "byte_size": len(image.data),
                    "sha256": image.sha256,
                }
                saved_frames.append(evidence)
            else:
                evidence = media
            frames.append({
                "frame_id": f"F{len(frames) + 1:04d}",
                "frame_index": sample.frame_index,
                "time_seconds": sample.time_seconds,
                "timestamp_seconds": sample.time_seconds,
                "media_id": evidence["media_id"],
                "sha256": evidence["sha256"],
                "preview_url": f"/media/images/{evidence['media_id']}/content",
                "width": width,
                "height": height,
                "detections": output["detections"],
                "inference_ms": output["inference_ms"],
                "model": frame_model,
                "input_transform": transform,
                "observations": observations,
            })
            with connect(self.database) as connection:
                connection.execute(
                    """UPDATE analysis_task SET progress_completed=?, progress_total=?, updated_at=?
                       WHERE task_id=?""",
                    (len(frames), max(len(frames), target), utc_now(), task["task_id"]),
                )
        if not frames:
            raise MediaValidationError("video_no_timestamped_frames")
        if use_deepseek:
            return {
                "frames": frames,
                "events": merge_vision_observations(frames, media_type=media["media_type"], sample_hz=SAMPLE_HZ),
                "rules": VISION_RULES,
                "rule_version": VISION_RULE_VERSION,
                "sample_hz": SAMPLE_HZ if video else None,
            }
        return {
            "frames": frames,
            "events": merge_observations(frames, media_type=media["media_type"], sample_hz=SAMPLE_HZ),
            "rules": RULES,
            "rule_version": RULE_VERSION,
            "sample_hz": SAMPLE_HZ if video else None,
        }
