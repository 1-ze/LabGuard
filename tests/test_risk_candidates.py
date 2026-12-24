"""Tests of frame-level visual cues and time fusion, using controlled fixtures."""
import unittest

import numpy as np
import cv2

from labguard.detection import decode_detections
from labguard.risk_candidates import inspect_frame, merge_observations


FRAME = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))
REGIONS = [{"roi_type": name, "polygon": FRAME}
           for name in ("operation_area", "safety_passage")]


def detected(label, box):
    return {"label": label, "bbox": list(box), "object_id": f"obj-{label}"}


def sampled(index, observations, *, time=None):
    return {"frame_id": f"F{index:03}", "frame_index": index,
            "time_seconds": float(index if time is None else time), "observations": observations}


class LocalRiskCandidatesTests(unittest.TestCase):
    def setUp(self):
        self.image = np.full((320, 400, 3), (158, 63, 45), dtype=np.uint8)
        self.person = detected("person", (.2, .12, .6, .92))

    def test_optional_obstacles_preserve_person_phone_contract(self):
        rows = [[64., 50., 101., 202., .9, 56.], [40., 100., 150., 260., .8, 0.]]
        self.assertEqual([item["label"] for item in decode_detections(rows, 640, 640)], ["person"])
        result = decode_detections(rows, 640, 640, include_obstacles=True)
        self.assertEqual([item["label"] for item in result], ["person", "chair"])

    def test_apparel_appearance_and_occlusion(self):
        candidate = inspect_frame(self.image, [self.person], REGIONS, requested_risks=["R1"])[0]
        self.assertEqual(candidate["metrics"]["apparel"], "possible_no_coat")
        self.image[70:210, 100:232] = (234, 220, 217)
        clear = inspect_frame(self.image, [self.person], REGIONS, requested_risks=["R1"])[0]
        self.assertEqual(clear["metrics"]["apparel"], "light_coat_like")
        occluder = detected("person", (.31, .25, .55, .69))
        unclear = inspect_frame(self.image, [self.person, occluder], REGIONS, requested_risks=["R1"])[0]
        self.assertEqual(unclear["state"], "uncertain")

    def test_smoke_like_pixels_and_background_negative(self):
        height, width = self.image.shape[:2]
        synthetic_plume = np.zeros((height, width), dtype=np.float32)
        cv2.ellipse(synthetic_plume, (width // 2, height // 2), (55, 35), 0, 0, 360, 1., -1)
        cv2.ellipse(synthetic_plume, (width // 2 + 32, height // 2 - 29), (38, 33), 0, 0, 360, 1., -1)
        alpha = cv2.GaussianBlur(synthetic_plume, (0, 0), 10)[:, :, None]
        composite = ((1 - alpha) * self.image + alpha * (167, 167, 167)).astype(np.uint8)
        self.assertEqual(inspect_frame(self.image, [], [], requested_risks=["R2"]), [])
        candidates = inspect_frame(composite, [], [], requested_risks=["R2"])
        self.assertTrue(candidates)
        self.assertEqual(candidates[0]["state"], "candidate")
        self.assertLess(candidates[0]["bbox"][0], 0.6)

    def test_real_polygon_overlap_and_missing_passage(self):
        triangle = ((0.0, 0.0), (0.0, 1.0), (1.0, 1.0))
        rois = [{"roi_type": "safety_passage", "polygon": triangle}]
        chair = detected("chair", (.2, .40, .5, .82))
        out = detected("bench", (.65, .2, .92, .45))
        found = inspect_frame(self.image, [chair, out, self.person], rois, requested_risks=["R3"])
        self.assertEqual([item["state"] for item in found], ["candidate", "clear"])
        self.assertGreater(found[0]["metrics"]["object_overlap"], .8)
        self.assertEqual(inspect_frame(self.image, [chair], [], requested_risks=["R3"]), [])

    def test_image_never_claims_persistence(self):
        chair = detected("chair", (.2, .4, .5, .82))
        candidates = inspect_frame(self.image, [chair], REGIONS, requested_risks=["R3"])
        outcome = merge_observations([sampled(0, candidates)], media_type="image")[0]
        self.assertEqual(outcome["decision"], "human_review")
        self.assertEqual(outcome["evidence_ids"], ["F000"])
        self.assertIsNone(outcome["start_seconds"])
        self.assertIsNone(outcome["start_frame"])

    def test_merged_obstacle_uses_actual_time_and_leaves_large_gaps(self):
        chair = detected("chair", (.2, .4, .5, .82))
        observation = inspect_frame(self.image, [chair], REGIONS, requested_risks=["R3"])
        frames = [sampled(i, observation, time=t) for i, t in enumerate([.03, 1.05, 2.01, 3.08, 7.2])]
        events = merge_observations(frames, media_type="video")
        self.assertEqual([e["decision"] for e in events], ["suspected", "human_review"])
        self.assertEqual(events[0]["relation"], "stationary_obstacle")
        self.assertEqual(events[0]["observed_seconds"], 3.05)
        self.assertEqual(events[0]["representative_frame_id"], "F002")
        self.assertEqual(events[1]["evidence_ids"], ["F004"])

    def test_stationarity_is_evaluated_in_a_local_interval(self):
        frames = []
        for index, x in enumerate([.08, .15, .25, .31, .31, .31, .31, .31]):
            box = detected("chair", (x, .39, x + .18, .64))
            observation = inspect_frame(self.image, [box], REGIONS, requested_risks=["R3"])
            frames.append(sampled(index, observation))
        event = merge_observations(frames, media_type="video")[0]
        self.assertEqual(event["relation"], "stationary_obstacle")
        self.assertGreaterEqual(event["rule_window_start_seconds"], 2.0)
        self.assertGreaterEqual(event["rule_window_end_seconds"], 6.0)

    def test_phone_table_context_and_sustained_motion(self):
        frames, static_frames = [], []
        for i in range(4):
            label = "phone"
            initial = .36
            moved = .36 + 0.025 * i
            fixed_phone = detected(label, (initial, .42, initial + .04, .50))
            moving_phone = detected(label, (moved, .42, moved + .04, .50))
            for target, device in ((frames, moving_phone), (static_frames, fixed_phone)):
                objects = [device, self.person]
                obs = inspect_frame(self.image, objects, REGIONS, requested_risks=["R4"])
                target.append(sampled(i, obs))
        stationary = merge_observations(static_frames, media_type="video")[0]
        moving = merge_observations(frames, media_type="video")[0]
        self.assertEqual(stationary["relation"], "possible_static_phone")
        self.assertEqual(stationary["decision"], "human_review")
        self.assertEqual(moving["relation"], "possible_handling")
        self.assertEqual(moving["decision"], "suspected")
        self.assertEqual(moving["rule_applicability"], "requires_human_review")
        self.assertEqual(moving["rule_refs"], [])
        phone_only = inspect_frame(self.image, [fixed_phone], REGIONS, requested_risks=["R4"])
        self.assertEqual(phone_only[0]["metrics"]["relation"], "unassociated_phone")
        self.assertEqual(merge_observations([sampled(0, phone_only)], media_type="image"), [])

    def test_one_missing_observation_does_not_contribute_to_merge(self):
        obs = inspect_frame(self.image, [self.person], REGIONS, requested_risks=["R1"])
        frames = [sampled(0, obs), sampled(1, []), sampled(2, obs), sampled(3, obs)]
        merged = merge_observations(frames, media_type="video")[0]
        self.assertEqual(merged["decision"], "suspected")
        self.assertEqual(merged["evidence_ids"], ["F000", "F002", "F003"])

