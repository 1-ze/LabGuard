import math
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from labguard.detection import (  # noqa: E402
    DetectionUnavailable, LocalObjectDetector, decode_detections, letterbox_geometry, sample_indices,
)


class DetectionTests(unittest.TestCase):
    def test_landscape_padding_and_inverse(self):
        self.assertEqual(letterbox_geometry(1600, 900)["pad"], (0, 140))
        row = decode_detections([[64., 176., 320., 320., .9, 0.]], 1600, 900)[0]
        self.assertEqual(row["bbox"], [.1, .1, .5, .5])
        self.assertEqual(row["label"], "person")

    def test_portrait_inverse(self):
        row = decode_detections([[176., 64., 320., 320., .8, 67.]], 900, 1600)[0]
        self.assertEqual(row["bbox"], [.1, .1, .5, .5])
        self.assertEqual(row["label"], "phone")

    def test_only_supported_classes_and_threshold(self):
        rows = [[0., 0., 100., 100., .95, 15.], [0., 0., 100., 100., .2, 0.],
                [1., 1., 100., 100., .7, 67.]]
        result = decode_detections(rows, 640, 640)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["coco_class_id"], 67)

    def test_no_detection_not_synthesized(self):
        self.assertEqual(decode_detections([], 640, 640), [])

    def test_padded_or_empty_box_dropped(self):
        self.assertEqual(decode_detections([[0., 0., 30., 20., .9, 0.]], 1600, 900), [])
        self.assertEqual(decode_detections([[1., 1., 1., 2., .9, 0.]], 640, 640), [])

    def test_clipping(self):
        result = decode_detections([[-20., -10., 700., 700., .9, 0.]], 640, 640)
        self.assertEqual(result[0]["bbox"], [0., 0., 1., 1.])

    def test_invalid_scores_classes_and_geometry_rejected(self):
        for row in [[0., 0., 1., 1., math.nan, 0.], [0., 0., 1., 1., 1.1, 0.],
                    [0., 0., 1., 1., .9, 80.], [0., 0., 1., 1., .9, .5],
                    [3., 0., 1., 1., .9, 0.], [0., 0., 1., 1., .9]]:
            with self.subTest(row=row), self.assertRaises(DetectionUnavailable):
                decode_detections([row], 640, 640)

    def test_threshold_and_size_limits(self):
        for threshold in [0., -1., 1.01, math.inf, math.nan]:
            with self.assertRaises(ValueError):
                decode_detections([], 640, 640, threshold=threshold)
        for size in [(0, 10), (8193, 10), (6000, 6000), (True, 10)]:
            with self.assertRaises(ValueError):
                letterbox_geometry(*size)

    def test_sample_indices_keep_source_timing(self):
        self.assertEqual(sample_indices(25., 175), [0, 25, 50, 75, 100, 125, 150])
        self.assertEqual(sample_indices(1., 1), [0])

    def test_video_limits(self):
        for fps, count in [(0., 10), (math.nan, 10), (121., 10), (30., 901), (30., 0), (120., 3601)]:
            with self.assertRaises(ValueError):
                sample_indices(fps, count)

    def test_missing_or_tampered_model_fails_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "model.onnx"
            with self.assertRaises(DetectionUnavailable):
                LocalObjectDetector(path)
            path.write_bytes(b"not an approved model")
            with self.assertRaises(DetectionUnavailable):
                LocalObjectDetector(path)


if __name__ == "__main__":
    unittest.main()
