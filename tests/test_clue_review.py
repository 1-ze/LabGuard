import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import test_object_inference as fixtures

from labguard.clue_review import ReviewRequest, relation


class GeometryTests(unittest.TestCase):
    def test_inside_edge_outside_and_no_roi(self):
        polygon = [(0.2, 0.2), (0.8, 0.2), (0.8, 0.8), (0.2, 0.8)]
        self.assertEqual(relation((0.3, 0.3, 0.5, 0.5), polygon), "inside")
        self.assertEqual(relation((0, 0.3, 0.3, 0.5), polygon), "edge_overlap")
        self.assertEqual(relation((0, 0, 0.1, 0.1), polygon), "outside")
        self.assertEqual(relation((0, 0, 1, 1), None), "unassessed")
        self.assertEqual(relation((0, 0.3, 0.4, 0.5), polygon), "inside")

    def test_crossing_without_contained_vertices(self):
        self.assertEqual(
            relation((0.1, 0.45, 0.9, 0.55), [(0.2, 0.1), (0.3, 0.1), (0.3, 0.9), (0.2, 0.9)]),
            "edge_overlap",
        )

    def test_concave(self):
        p = [(0, 0), (1, 0), (1, 0.3), (0.3, 0.3), (0.3, 1), (0, 1)]
        self.assertEqual(relation((0.6, 0.6, 0.8, 0.8), p), "outside")

    def test_invalid_polygon(self):
        with self.assertRaises(ValueError):
            ReviewRequest(
                detection_id="a" * 32,
                operation_area=[(0, 0), (1, 1)],
                decision="needs_check",
                reviewer="C",
                opinion="test",
            )


class ReviewAPITests(unittest.TestCase):
    setUp = fixtures.ObjectAPITests.setUp
    tearDown = fixtures.ObjectAPITests.tearDown
    detect = fixtures.ObjectAPITests.detect

    def test_review_roundtrip_snapshot_and_missing_result(self):
        d = self.detect().json()
        request = {
            "detection_id": d["detection_id"],
            "operation_area": [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]],
            "decision": "needs_check",
            "reviewer": "C-test",
            "opinion": "QA only, not AB review",
        }
        r = self.client.post("/clues/reviews", json=request)
        self.assertEqual(r.status_code, 201, r.text)
        saved = r.json()
        self.assertEqual(saved["detection"], d)
        got = self.client.get("/clues/reviews/" + saved["review_id"])
        self.assertEqual(got.json(), saved)
        self.assertFalse(saved["risk_analysis_available"])
        request["opinion"] = "second independent snapshot"
        second = self.client.post("/clues/reviews", json=request).json()
        self.assertNotEqual(second["review_id"], saved["review_id"])
        self.assertEqual(
            self.client.get("/clues/reviews/" + saved["review_id"]).json()["opinion"],
            "QA only, not AB review",
        )
        request["detection_id"] = "f" * 32
        self.assertEqual(self.client.post("/clues/reviews", json=request).status_code, 404)

    def test_review_without_roi_and_invalid_inputs(self):
        d = self.detect().json()
        request = {
            "detection_id": d["detection_id"],
            "decision": "dismissed",
            "reviewer": "C",
            "opinion": "QA",
        }
        self.assertEqual(self.client.post("/clues/reviews", json=request).status_code, 201)
        request["operation_area"] = [[0, 0], [1, 1], [0, 1], [1, 0]]
        self.assertEqual(self.client.post("/clues/reviews", json=request).status_code, 422)
        self.assertEqual(self.client.get("/clues/reviews/invalid").status_code, 404)
