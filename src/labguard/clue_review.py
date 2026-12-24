"""Geometry clues and immutable human review snapshots; never risk-task execution."""

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import Field, model_validator

from .object_inference import COORD, HEX_ID, StrictModel
from .roi import validate_polygon


class ReviewRequest(StrictModel):
    detection_id: str = Field(pattern=HEX_ID)
    operation_area: list[tuple[COORD, COORD]] | None = Field(default=None, max_length=100)
    decision: Literal["needs_check", "dismissed", "clue_confirmed"]
    reviewer: str = Field(min_length=1, max_length=80)
    opinion: str = Field(min_length=1, max_length=2000)
    source_frame_id: str | None = Field(default=None, pattern=r"^V00[1-3]-F\d{2,4}$")
    source_note: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def check(self):
        if not self.reviewer.strip() or not self.opinion.strip():
            raise ValueError("reviewer and opinion required")
        if self.operation_area is not None:
            validate_polygon(self.operation_area)
        return self


def cross(a, b, p):
    return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])


def on_edge(a, b, p):
    return abs(cross(a, b, p)) < 1e-12 and all(
        min(a[i], b[i]) - 1e-12 <= p[i] <= max(a[i], b[i]) + 1e-12 for i in (0, 1)
    )


def inside(p, polygon):
    result = False
    for a, b in zip(polygon, polygon[1:] + polygon[:1]):
        if on_edge(a, b, p):
            return True
        if (a[1] > p[1]) != (b[1] > p[1]) and p[0] < (b[0] - a[0]) * (p[1] - a[1]) / (
            b[1] - a[1]
        ) + a[0]:
            result = not result
    return result


def relation(box, polygon):
    if polygon is None:
        return "unassessed"
    x1, y1, x2, y2 = box
    if inside(((x1 + x2) / 2, (y1 + y2) / 2), polygon):
        return "inside"
    corners = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
    if any(inside(p, polygon) for p in corners) or any(
        x1 <= p[0] <= x2 and y1 <= p[1] <= y2 for p in polygon
    ):
        return "edge_overlap"
    for a, b in zip(corners, corners[1:] + corners[:1]):
        for c, d in zip(polygon, polygon[1:] + polygon[:1]):
            if cross(a, b, c) * cross(a, b, d) < 0 and cross(c, d, a) * cross(c, d, b) < 0:
                return "edge_overlap"
    return "outside"


def save_review(
    directory: Path,
    request: ReviewRequest,
    detection: dict,
    references: dict,
    source_context: dict | None = None,
):
    record = {
        "kind": "labguard_clue_review",
        "schema_version": 1,
        "review_id": uuid4().hex,
        "created_at": datetime.now(timezone.utc).isoformat(),
        **request.model_dump(mode="json"),
        "detection": detection,
        "relations": [
            {
                "object_id": d["object_id"],
                "label": d["label"],
                "relation": relation(d["bbox"], request.operation_area),
            }
            for d in detection["detections"]
        ],
        "references": references,
        "source_context": source_context,
        "phone_rule": "尚未取得适用手机限制；不能据此认定违规。",
        "limits": "几何关系不推断使用者或持续行为；确认线索不是确认违规；无框不表示安全。",
        "risk_analysis_available": False,
    }
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / (record["review_id"] + ".json")).open("x", encoding="utf-8") as f:
        json.dump(record, f, ensure_ascii=False, indent=2)
    return record


def load_review(directory: Path, review_id: str):
    if not re.fullmatch(HEX_ID, review_id):
        raise FileNotFoundError
    return json.loads((directory / (review_id + ".json")).read_text(encoding="utf-8"))
