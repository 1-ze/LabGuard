"""Optional local object detector. Outputs are not RiskEvent judgments."""
from __future__ import annotations

import hashlib
import math
from pathlib import Path
import time

MODEL_SHA256 = "a77dd863933f184a19e84361c64b788228a7c7dacc2c78939239a96ad3efca3b"
LABELS = {0: "person", 67: "phone"}
# Movable COCO classes with a meaningful corridor obstruction footprint.
OBSTACLE_LABELS = {
    1: "bicycle", 3: "motorcycle", 13: "bench", 24: "backpack",
    26: "handbag", 28: "suitcase", 56: "chair", 57: "couch",
    58: "potted_plant", 60: "dining_table",
}
INPUT_SIZE = 640


class DetectionUnavailable(RuntimeError):
    pass


def letterbox_geometry(width: int, height: int) -> dict:
    if type(width) is not int or type(height) is not int or min(width, height) < 1:
        raise ValueError("invalid image dimensions")
    if width * height > 16_000_000 or max(width, height) > 8192:
        raise ValueError("image dimensions exceed existing upload limits")
    ratio = min(INPUT_SIZE / width, INPUT_SIZE / height)
    resized = (max(1, round(width * ratio)), max(1, round(height * ratio)))
    left = (INPUT_SIZE - resized[0]) // 2
    top = (INPUT_SIZE - resized[1]) // 2
    return {"size": resized, "pad": (left, top),
            "scale_x": resized[0] / width, "scale_y": resized[1] / height}


def decode_detections(rows, width: int, height: int, *, threshold: float = 0.25,
                      include_obstacles: bool = False) -> list[dict]:
    if not isinstance(threshold, (int, float)) or not math.isfinite(threshold) or not 0 < threshold <= 1:
        raise ValueError("threshold must be finite and within (0, 1]")
    geometry = letterbox_geometry(width, height)
    left, top = geometry["pad"]
    labels = LABELS | OBSTACLE_LABELS if include_obstacles else LABELS
    results = []
    for row in rows:
        if len(row) != 6 or not all(isinstance(x, (float, int)) and math.isfinite(x) for x in row):
            raise DetectionUnavailable("model output must contain finite xyxy score class rows")
        x1, y1, x2, y2, score, class_id = row
        if not 0 <= score <= 1 or class_id != int(class_id) or not 0 <= class_id < 80:
            raise DetectionUnavailable("invalid model score or class")
        if x2 < x1 or y2 < y1:
            raise DetectionUnavailable("unordered model box")
        if int(class_id) not in labels or score < threshold:
            continue
        box = [max(0., min(1., (x1 - left) / geometry["scale_x"] / width)),
               max(0., min(1., (y1 - top) / geometry["scale_y"] / height)),
               max(0., min(1., (x2 - left) / geometry["scale_x"] / width)),
               max(0., min(1., (y2 - top) / geometry["scale_y"] / height))]
        if box[2] <= box[0] or box[3] <= box[1]:
            continue
        results.append({"label": labels[int(class_id)], "coco_class_id": int(class_id),
                        "bbox": [round(x, 6) for x in box], "score": round(score, 6),
                        "score_meaning": "预训练目标检测分数，不是违规概率或实验室识别准确率"})
    results.sort(key=lambda d: (-d["score"], d["label"], d["bbox"]))
    if include_obstacles:
        primary = [item for item in results if item["coco_class_id"] in LABELS]
        extended = [item for item in results if item["coco_class_id"] not in LABELS]
        results = primary + extended
    return [{"object_id": f"obj-{i+1:03d}", **d} for i, d in enumerate(results[:100])]


def sample_indices(fps: float, frame_count: int, max_seconds: float = 30.) -> list[int]:
    if not math.isfinite(fps) or not 0 < fps <= 120 or not 0 < frame_count <= 3600:
        raise ValueError("video fps or frame count outside pilot limits")
    if frame_count / fps > max_seconds + 1e-6:
        raise ValueError("video exceeds pilot duration")
    return sorted({min(frame_count - 1, round(second * fps))
                   for second in range(min(30, math.ceil(frame_count / fps)))})


class LocalObjectDetector:
    def __init__(self, model_path: Path, threshold: float = 0.25):
        if not model_path.is_file() or model_path.stat().st_size > 20 * 1024**2:
            raise DetectionUnavailable("approved model is missing or oversized")
        with model_path.open("rb") as stream:
            hasher = hashlib.sha256()
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                hasher.update(chunk)
            actual = hasher.hexdigest()
        if actual != MODEL_SHA256:
            raise DetectionUnavailable("model hash differs from approved published file")
        try:
            import onnxruntime as ort
            import numpy as np
            import cv2
        except ImportError as error:
            raise DetectionUnavailable("optional pilot dependencies are not installed") from error
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        options.log_severity_level = 3
        self.session = ort.InferenceSession(str(model_path), sess_options=options,
                                            providers=["CPUExecutionProvider"])
        inputs = self.session.get_inputs()
        if len(inputs) != 1 or inputs[0].type != "tensor(float)" or inputs[0].shape != [1, 3, 640, 640]:
            raise DetectionUnavailable("unexpected approved model input")
        self.input_name = inputs[0].name
        self.threshold, self.np, self.cv2 = threshold, np, cv2
        self.version = ort.__version__
        self.metadata = {"model": "YOLOv10n COCO ONNX", "model_sha256": actual,
                         "provider": "CPUExecutionProvider", "onnxruntime_version": self.version,
                         "score_threshold": threshold, "training_performed": False,
                         "image_data_sent_externally": False, "license": "AGPL-3.0"}

    def detect_rgb(self, rgb, *, include_obstacles: bool = False) -> dict:
        np, cv2 = self.np, self.cv2
        if rgb.ndim != 3 or rgb.shape[2] != 3 or rgb.dtype != np.uint8:
            raise ValueError("expected decoded uint8 RGB image")
        height, width = rgb.shape[:2]
        geometry = letterbox_geometry(width, height)
        resized = cv2.resize(rgb, geometry["size"], interpolation=cv2.INTER_LINEAR)
        canvas = np.full((640, 640, 3), 114, dtype=np.uint8)
        left, top = geometry["pad"]
        canvas[top:top+resized.shape[0], left:left+resized.shape[1]] = resized
        tensor = np.ascontiguousarray(canvas.transpose(2, 0, 1)[None], dtype=np.float32) / 255.
        begin = time.perf_counter()
        outputs = self.session.run(None, {self.input_name: tensor})
        elapsed = (time.perf_counter() - begin) * 1000
        if len(outputs) != 1 or outputs[0].ndim != 3 or outputs[0].shape[0] != 1 or outputs[0].shape[2] != 6:
            raise DetectionUnavailable("unexpected approved model output; not guessing decoder")
        detections = decode_detections(outputs[0][0].tolist(), width, height, threshold=self.threshold,
                                       include_obstacles=include_obstacles)
        return {"width": width, "height": height, "inference_ms": round(elapsed, 2),
                "detections": detections, "status": "object_detection_completed",
                "risk_analysis_available": False, "risk_events": [],
                "warning": ("人员、手机与选定 COCO 障碍物目标；未检出不代表场景安全。"
                            if include_obstacles else "仅人员/手机目标检测；未检出不代表没有目标或场景安全。")}
