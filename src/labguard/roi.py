"""ROI validation and geometry helpers.

Deterministic, dependency-free checks accept only simple normalized polygons.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from math import isclose
from typing import Iterable, Sequence

Point = tuple[float, float]


class ROIType(str, Enum):
    OPERATION_AREA = "operation_area"
    SAFETY_PASSAGE = "safety_passage"


class ROIValidationError(ValueError):
    """Raised when a normalized ROI polygon is invalid."""


@dataclass(frozen=True)
class NormalizedROI:
    roi_type: ROIType
    polygon: tuple[Point, ...]

    @classmethod
    def build(cls, roi_type: ROIType | str, polygon: Iterable[Sequence[float]]) -> "NormalizedROI":
        parsed_type = ROIType(roi_type)
        parsed_polygon = tuple((float(point[0]), float(point[1])) for point in polygon)
        validate_polygon(parsed_polygon)
        return cls(roi_type=parsed_type, polygon=parsed_polygon)


def polygon_area(polygon: Sequence[Point]) -> float:
    """Return the absolute shoelace area for a normalized polygon."""

    total = 0.0
    for index, (x1, y1) in enumerate(polygon):
        x2, y2 = polygon[(index + 1) % len(polygon)]
        total += x1 * y2 - x2 * y1
    return abs(total) / 2.0


def validate_polygon(polygon: Sequence[Point]) -> None:
    if len(polygon) < 3:
        raise ROIValidationError("A polygon requires at least three points")

    if len(set(polygon)) != len(polygon):
        raise ROIValidationError("ROI vertices must be distinct; omit the closing repeated vertex")

    for x, y in polygon:
        if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
            raise ROIValidationError("ROI coordinates must be normalized to [0, 1]")

    if isclose(polygon_area(polygon), 0.0, abs_tol=1e-9):
        raise ROIValidationError("ROI polygon area must be greater than zero")

    def orientation(a: Point, b: Point, c: Point) -> float:
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    def on_segment(a: Point, b: Point, c: Point) -> bool:
        return (
            min(a[0], b[0]) - 1e-12 <= c[0] <= max(a[0], b[0]) + 1e-12
            and min(a[1], b[1]) - 1e-12 <= c[1] <= max(a[1], b[1]) + 1e-12
        )

    def intersects(a: Point, b: Point, c: Point, d: Point) -> bool:
        values = [
            orientation(a, b, c),
            orientation(a, b, d),
            orientation(c, d, a),
            orientation(c, d, b),
        ]
        if values[0] * values[1] < 0 and values[2] * values[3] < 0:
            return True
        return any(
            isclose(value, 0, abs_tol=1e-12) and on_segment(x, y, z)
            for value, x, y, z in [
                (values[0], a, b, c),
                (values[1], a, b, d),
                (values[2], c, d, a),
                (values[3], c, d, b),
            ]
        )

    for index, a in enumerate(polygon):
        b = polygon[(index + 1) % len(polygon)]
        for other in range(index + 1, len(polygon)):
            if other == index + 1 or (index == 0 and other == len(polygon) - 1):
                continue
            if intersects(a, b, polygon[other], polygon[(other + 1) % len(polygon)]):
                raise ROIValidationError("ROI polygon must not self-intersect")


def denormalize_polygon(polygon: Sequence[Point], width: int, height: int) -> list[tuple[int, int]]:
    if width <= 0 or height <= 0:
        raise ValueError("Image width and height must be positive")
    validate_polygon(polygon)
    return [(round(x * width), round(y * height)) for x, y in polygon]


RISK_REQUIRED_ROIS: dict[str, frozenset[ROIType]] = {
    "R1": frozenset({ROIType.OPERATION_AREA}),
    "R2": frozenset(),
    "R3": frozenset({ROIType.SAFETY_PASSAGE}),
    "R4": frozenset({ROIType.OPERATION_AREA}),
}


def missing_required_rois(risk_id: str, available: Iterable[ROIType | str]) -> frozenset[ROIType]:
    if risk_id not in RISK_REQUIRED_ROIS:
        raise KeyError(f"Unknown risk id: {risk_id}")
    available_types = {ROIType(item) for item in available}
    return RISK_REQUIRED_ROIS[risk_id] - available_types
