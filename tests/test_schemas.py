import sys
import unittest
from pathlib import Path

from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from labguard.schemas import (  # noqa: E402
    AnalysisMode,
    AnalysisRequest,
    AnalysisResponse,
    MediaType,
    RiskEvent,
    ROIPayload,
)


class SchemaTests(unittest.TestCase):
    def test_self_intersection_rejected_even_with_nonzero_area(self):
        with self.assertRaises(ValidationError):
            ROIPayload(
                roi_type="operation_area", polygon=[(0.1, 0.1), (0.9, 0.8), (0.1, 0.9), (0.8, 0.1)]
            )

    def test_duplicate_vertex_rejected(self):
        with self.assertRaises(ValidationError):
            ROIPayload(
                roi_type="operation_area", polygon=[(0.1, 0.1), (0.9, 0.1), (0.9, 0.9), (0.1, 0.1)]
            )

    def test_duplicate_roi_types_rejected(self):
        roi = ROIPayload(roi_type="operation_area", polygon=[(0.1, 0.1), (0.9, 0.1), (0.9, 0.9)])
        with self.assertRaises(ValidationError):
            AnalysisRequest(
                task_id="duplicate-roi",
                mode="temporary_upload",
                media_type="image",
                media_id="a" * 32,
                temporary_rois=[roi, roi],
            )

    def test_media_reference_is_required_and_unambiguous(self):
        for fields in [{}, {"media_id": "a" * 32, "media_path": "old.jpg"}]:
            with self.assertRaises(ValidationError):
                AnalysisRequest(task_id="ref", mode="no_roi", media_type="image", **fields)

    def test_image_cannot_confirm_persistent_phone_use(self):
        event = RiskEvent(
            risk_id="R4",
            decision="confirmed",
            confidence=0.9,
            reason="one image",
            needs_human_review=False,
        )
        with self.assertRaises(ValidationError):
            AnalysisResponse(
                task_id="image", status="completed", media_type="image", events=[event]
            )

    def test_human_review_does_not_overwrite_model_decision(self):
        event = RiskEvent(
            risk_id="R4",
            decision="suspected",
            confidence=0.6,
            reason="candidate",
            needs_human_review=True,
            human_review={
                "conclusion": "excluded_risk",
                "reviewed_by": "tester",
                "reviewed_at": "2026-10-12T12:00:00Z",
            },
        )
        self.assertEqual(event.decision.value, "suspected")
        self.assertEqual(event.human_review.conclusion.value, "excluded_risk")

    def test_image_event_cannot_claim_frame_range(self):
        event = RiskEvent(
            risk_id="R1",
            decision="suspected",
            confidence=0.6,
            reason="candidate",
            needs_human_review=True,
            start_frame=3,
        )
        with self.assertRaises(ValidationError):
            AnalysisResponse(
                task_id="image", status="completed", media_type="image", events=[event]
            )

    def test_fixed_scene_requires_scene_id(self):
        with self.assertRaises(ValidationError):
            AnalysisRequest(
                task_id="task-1",
                mode=AnalysisMode.FIXED_SCENE,
                media_type=MediaType.IMAGE,
                media_path="example.jpg",
            )

    def test_temporary_roi_satisfies_operation_area_risks(self):
        request = AnalysisRequest(
            task_id="task-2",
            mode=AnalysisMode.TEMPORARY_UPLOAD,
            media_type=MediaType.IMAGE,
            media_path="example.jpg",
            requested_risks=["R1", "R2", "R3", "R4"],
            temporary_rois=[
                ROIPayload(
                    roi_type="operation_area",
                    polygon=[(0.1, 0.5), (0.9, 0.5), (0.9, 0.9), (0.1, 0.9)],
                )
            ],
        )
        self.assertEqual(request.missing_rois_by_risk(), {"R3": ["safety_passage"]})

    def test_no_roi_mode_skips_only_spatial_risks(self):
        request = AnalysisRequest(
            task_id="task-3",
            mode=AnalysisMode.NO_ROI,
            media_type=MediaType.VIDEO,
            media_path="example.mp4",
        )
        self.assertEqual(
            request.missing_rois_by_risk(),
            {
                "R1": ["operation_area"],
                "R3": ["safety_passage"],
                "R4": ["operation_area"],
            },
        )

    def test_duplicate_risks_are_rejected(self):
        with self.assertRaises(ValidationError):
            AnalysisRequest(
                task_id="task-4",
                mode=AnalysisMode.NO_ROI,
                media_type=MediaType.IMAGE,
                media_path="example.jpg",
                requested_risks=["R2", "R2"],
            )


if __name__ == "__main__":
    unittest.main()
