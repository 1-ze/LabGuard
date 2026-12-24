"""Isolated local object inference and immutable records, separate from risk tasks."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .detection import MODEL_SHA256
from .media import MAX_UPLOAD_BYTES

HEX_ID = r"^[a-f0-9]{32}$"
SHA256 = r"^[a-f0-9]{64}$"
COORD = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
MAX_RECORD_BYTES = 128 * 1024


class ObjectInferenceError(RuntimeError):
    def __init__(self, code: str, status_code: int = 503):
        super().__init__(code)
        self.code, self.status_code = code, status_code


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class ObjectRequest(StrictModel):
    media_id: str = Field(pattern=HEX_ID)


class ObjectBox(StrictModel):
    object_id: str = Field(pattern=r"^obj-\d{3}$")
    label: Literal["person", "phone"]
    coco_class_id: Literal[0, 67]
    bbox: tuple[COORD, COORD, COORD, COORD]
    score: float = Field(ge=0, le=1)
    score_meaning: str = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def valid_box(self):
        if self.bbox[0] >= self.bbox[2] or self.bbox[1] >= self.bbox[3]:
            raise ValueError("box must have positive area")
        if (self.label, self.coco_class_id) not in {("person", 0), ("phone", 67)}:
            raise ValueError("label and class mismatch")
        return self


class ObjectModelInfo(StrictModel):
    model: Literal["YOLOv10n COCO ONNX"]
    model_sha256: Literal[MODEL_SHA256]
    provider: Literal["CPUExecutionProvider"]
    onnxruntime_version: str = Field(min_length=1, max_length=40)
    score_threshold: Literal[0.25]
    training_performed: Literal[False]
    image_data_sent_externally: Literal[False]
    license: Literal["AGPL-3.0"]


class WorkerOutput(StrictModel):
    width: int = Field(gt=0, le=8192)
    height: int = Field(gt=0, le=8192)
    inference_ms: float = Field(ge=0)
    detections: list[ObjectBox] = Field(max_length=100)
    status: Literal["object_detection_completed"]
    risk_analysis_available: Literal[False]
    risk_events: list[dict] = Field(max_length=0)
    warning: str = Field(min_length=1, max_length=500)
    model: ObjectModelInfo
    input_sha256: str = Field(pattern=SHA256)
    input_transform: Literal["rgb", "alpha_on_white"]

    @model_validator(mode="after")
    def valid_output(self):
        if self.width * self.height > 16_000_000:
            raise ValueError("image pixel limit")
        ids = [d.object_id for d in self.detections]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate object id")
        return self


class ObjectRecord(WorkerOutput):
    kind: Literal["labguard_object_result"] = "labguard_object_result"
    schema_version: Literal[1] = 1
    detection_id: str = Field(pattern=HEX_ID)
    media_id: str = Field(pattern=HEX_ID)
    preview_url: str
    created_at: datetime
    pipeline_elapsed_ms: float = Field(ge=0)

    @model_validator(mode="after")
    def valid_identity(self):
        if self.preview_url != f"/media/images/{self.media_id}/content":
            raise ValueError("preview identity mismatch")
        if self.created_at.tzinfo is None:
            raise ValueError("timestamp timezone required")
        return self


class FixedModelWorker:
    """Run trusted project code with bytes on stdin, no arbitrary shell/path input."""

    def __init__(self, root: Path | None = None, timeout_seconds: float = 45):
        self.root = root or Path(__file__).resolve().parents[2]
        self.python = Path(sys.executable) if root is None else (
            self.root / "projects/model_pilot_20261021/.venv/Scripts/python.exe"
        )
        self.script = self.root / "scripts/detect_uploaded_image.py"
        self.model = self.root / "models/yolov10n_onnx/yolov10n.onnx"
        self.timeout_seconds = timeout_seconds

    @property
    def configured(self):
        # File presence is configuration, not a successful runtime health probe.
        return all(p.is_file() for p in (self.python, self.script, self.model))

    def infer(self, image: bytes) -> dict:
        if not self.configured:
            raise ObjectInferenceError("object_runtime_not_configured")
        env = {key: value for key, value in os.environ.items() if key.upper() in {
            "PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "COMSPEC",
            "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS",
        }}
        env.update({"PYTHONUTF8": "1", "OMP_NUM_THREADS": "2"})
        try:
            process = subprocess.run(
                [str(self.python), "-I", str(self.script)], input=image,
                capture_output=True, timeout=self.timeout_seconds, shell=False,
                cwd=str(self.root), env=env,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
        except subprocess.TimeoutExpired as error:
            raise ObjectInferenceError("object_inference_timeout", 504) from error
        except OSError as error:
            raise ObjectInferenceError("object_runtime_unavailable") from error
        if process.returncode != 0:
            raise ObjectInferenceError("object_inference_failed")
        if not process.stdout or len(process.stdout) > MAX_RECORD_BYTES:
            raise ObjectInferenceError("invalid_object_output", 502)
        try:
            return json.loads(process.stdout.decode("utf-8"))
        except (UnicodeError, ValueError) as error:
            raise ObjectInferenceError("invalid_object_output", 502) from error


class ObjectResultStore:
    def __init__(self, directory: Path):
        self.directory = directory.resolve()

    def path_for(self, detection_id: str) -> Path:
        if not re.fullmatch(HEX_ID, detection_id):
            raise ObjectInferenceError("object_result_not_found", 404)
        path = self.directory / (detection_id + ".json")
        if path.resolve().parent != self.directory:
            raise ObjectInferenceError("invalid_object_result_path", 404)
        return path

    def save(self, record: ObjectRecord):
        raw = record.model_dump_json().encode("utf-8")
        if len(raw) > MAX_RECORD_BYTES:
            raise ObjectInferenceError("object_record_too_large")
        path = self.path_for(record.detection_id)
        self.directory.mkdir(parents=True, exist_ok=True)
        created = False
        try:
            # IDs are not returned until this exclusive write is complete.
            with path.open("xb") as target:
                created = True
                target.write(raw)
                target.flush()
                os.fsync(target.fileno())
        except Exception:
            if created:
                path.unlink(missing_ok=True)
            raise

    def get(self, detection_id: str) -> ObjectRecord:
        path = self.path_for(detection_id)
        if not path.is_file():
            raise ObjectInferenceError("object_result_not_found", 404)
        try:
            with path.open("rb") as source:
                raw = source.read(MAX_RECORD_BYTES + 1)
            if len(raw) > MAX_RECORD_BYTES:
                raise ValueError("record size limit")
            record = ObjectRecord.model_validate_json(raw)
            if record.detection_id != detection_id:
                raise ValueError("record id mismatch")
            return record
        except (OSError, ValueError, ValidationError) as error:
            raise ObjectInferenceError("object_record_unavailable") from error


def verified_media_bytes(media: dict, path: Path) -> bytes:
    if not path.is_file():
        raise ObjectInferenceError("media_file_missing", 404)
    try:
        with path.open("rb") as source:
            data = source.read(MAX_UPLOAD_BYTES + 1)
    except OSError as error:
        raise ObjectInferenceError("media_file_unavailable") from error
    if len(data) > MAX_UPLOAD_BYTES or hashlib.sha256(data).hexdigest() != media["sha256"]:
        raise ObjectInferenceError("media_integrity_mismatch", 409)
    return data


class ObjectInferenceService:
    def __init__(self, directory: Path, worker=None):
        self.store = ObjectResultStore(directory)
        self.worker = worker or FixedModelWorker()
        self.gate = threading.BoundedSemaphore(1)

    def detect(self, media: dict, path: Path) -> ObjectRecord:
        if not self.gate.acquire(blocking=False):
            raise ObjectInferenceError("object_inference_busy", 429)
        begin = time.perf_counter()
        try:
            image = verified_media_bytes(media, path)
            try:
                output = WorkerOutput.model_validate(self.worker.infer(image))
            except (ValidationError, TypeError, ValueError) as error:
                raise ObjectInferenceError("invalid_object_output", 502) from error
            if (output.input_sha256, output.width, output.height) != (
                media["sha256"], media["width"], media["height"],
            ):
                raise ObjectInferenceError("object_output_image_mismatch", 502)
            record = ObjectRecord(
                **output.model_dump(), detection_id=uuid4().hex, media_id=media["media_id"],
                preview_url=f"/media/images/{media['media_id']}/content",
                created_at=datetime.now(timezone.utc),
                pipeline_elapsed_ms=round((time.perf_counter() - begin) * 1000, 2),
            )
            try:
                self.store.save(record)
            except OSError as error:
                raise ObjectInferenceError("object_storage_unavailable") from error
            return record
        finally:
            self.gate.release()
