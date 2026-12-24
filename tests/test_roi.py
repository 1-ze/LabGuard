import sys
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from labguard.roi import (  # noqa: E402
    NormalizedROI,
    ROIType,
    ROIValidationError,
    denormalize_polygon,
    missing_required_rois,
    polygon_area,
)


class ROITests(unittest.TestCase):
    def test_valid_polygon_and_denormalization(self):
        roi = NormalizedROI.build(
            ROIType.OPERATION_AREA,
            [(0.1, 0.5), (0.9, 0.5), (0.95, 0.95), (0.05, 0.95)],
        )
        self.assertGreater(polygon_area(roi.polygon), 0)
        self.assertEqual(denormalize_polygon(roi.polygon, 1000, 500)[0], (100, 250))

    def test_rejects_out_of_range_coordinate(self):
        with self.assertRaises(ROIValidationError):
            NormalizedROI.build("operation_area", [(0, 0), (1.2, 0), (0, 1)])

    def test_rejects_zero_area_polygon(self):
        with self.assertRaises(ROIValidationError):
            NormalizedROI.build("safety_passage", [(0, 0), (0.5, 0.5), (1, 1)])

    def test_risk_roi_requirements(self):
        self.assertEqual(missing_required_rois("R2", []), frozenset())
        self.assertEqual(
            missing_required_rois("R3", ["operation_area"]),
            frozenset({ROIType.SAFETY_PASSAGE}),
        )
        self.assertEqual(missing_required_rois("R4", ["operation_area"]), frozenset())


if __name__ == "__main__":
    unittest.main()

