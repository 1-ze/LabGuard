import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from labguard.evaluation import evaluate_frozen, iou, match_image, metrics


def obj(label="phone", bbox=(0, 0, 1, 1), **kwargs):
    return {"label": label, "bbox": list(bbox), **kwargs}


class EvaluationTests(unittest.TestCase):
    def test_iou_threshold_inclusive(self):
        self.assertEqual(iou([0, 0, 1, 1], [0, 0, 0.5, 1]), 0.5)
        r = match_image([obj()], [obj(bbox=(0, 0, 0.5, 1), score=0.7)])
        self.assertEqual(r["classes"]["phone"]["tp"], 1)

    def test_duplicates_are_fp_score_order(self):
        r = match_image([obj()], [obj(score=0.3), obj(score=0.9)])
        self.assertEqual(r["matches"][0]["prediction_index"], 1)
        self.assertEqual(r["classes"]["phone"], metrics(1, 1, 0))

    def test_class_mismatch_and_missed_targets(self):
        r = match_image([obj()], [obj(label="person", score=0.8)])
        self.assertEqual(r["classes"]["phone"]["fn"], 1)
        self.assertEqual(r["classes"]["person"]["fp"], 1)

    def test_ignored_objects_not_fn_or_fp(self):
        r = match_image([obj(ignore=True)], [obj(score=0.9), obj(score=0.8)])
        self.assertEqual(r["classes"]["phone"], metrics(0, 0, 0))
        self.assertTrue(all(m["status"] == "ignored" for m in r["matches"]))

    def test_regular_duplicate_cannot_hide_in_ignore(self):
        r = match_image([obj(), obj(ignore=True)], [obj(score=0.9), obj(score=0.8)])
        self.assertEqual(r["classes"]["phone"]["fp"], 1)

    def test_zero_denominators(self):
        self.assertEqual(
            metrics(0, 0, 0),
            {"tp": 0, "fp": 0, "fn": 0, "precision": None, "recall": None, "f1": None},
        )
        self.assertIsNone(metrics(0, 0, 1)["precision"])
        self.assertEqual(metrics(0, 0, 1)["recall"], 0)

    def test_invalid_box_score_and_label(self):
        for item in [obj(bbox=(0, 0, 0, 1)), obj(label="smoke"), obj(score=float("nan"))]:
            with self.assertRaises(ValueError):
                match_image([], [{"score": 0.9, **item}])

    def test_frozen_set_coverage_and_identity(self):
        ref = {
            "status": "frozen",
            "reviewed_by": "synthetic-unit-fixture",
            "frozen_at": "unit-only",
            "annotation_policy": "unit-only",
            "development_source_groups": ["DEV"],
            "images": [
                {
                    "id": "UNIT",
                    "source_group": "TEST",
                    "image_sha256": "unit-hash",
                    "objects": [obj()],
                }
            ],
        }
        pred = [{"id": "UNIT", "image_sha256": "unit-hash", "detections": [obj(score=0.8)]}]
        self.assertEqual(evaluate_frozen(ref, pred)["classes"]["phone"]["tp"], 1)
        for change in [
            {"status": "pending"},
            {"reviewed_by": ""},
            {"development_source_groups": ["TEST"]},
        ]:
            with self.assertRaises(ValueError):
                evaluate_frozen({**ref, **change}, pred)
        for bad in [[], pred + pred, [{**pred[0], "image_sha256": "wrong"}]]:
            with self.assertRaises(ValueError):
                evaluate_frozen(ref, bad)
