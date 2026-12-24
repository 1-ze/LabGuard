"""Pydantic request and response schemas for the LabGuard V1 interface."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .roi import NormalizedROI, ROIType, ROIValidationError, missing_required_rois


class AnalysisMode(str, Enum):
    FIXED_SCENE = "fixed_scene"
    TEMPORARY_UPLOAD = "temporary_upload"
    NO_ROI = "no_roi"


class MediaType(str, Enum):
    IMAGE = "image"
    VIDEO = "video"


class TaskStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class RiskDecision(str, Enum):
    NORMAL = "normal"
    SUSPECTED = "suspected"
    CONFIRMED = "confirmed"
    HUMAN_REVIEW = "human_review"


RiskID = Literal["R1", "R2", "R3", "R4"]


class HumanReviewConclusion(str, Enum):
    CONFIRMED_RISK = "confirmed_risk"
    EXCLUDED_RISK = "excluded_risk"
    PENDING_INSPECTION = "pending_inspection"


class HumanReviewRecord(BaseModel):
    """Human judgement is a separate record, never an overwrite of model decision."""

    model_config = ConfigDict(extra="forbid")
    conclusion: HumanReviewConclusion
    reviewed_by: str = Field(min_length=1, max_length=100)
    reviewed_at: datetime
    note: str = Field(default="", max_length=2000)


class ROIPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    roi_type: ROIType
    polygon: list[tuple[float, float]] = Field(min_length=3, max_length=100)

    @model_validator(mode="after")
    def validate_normalized_polygon(self) -> "ROIPayload":
        try:
            NormalizedROI.build(self.roi_type, self.polygon)
        except ROIValidationError as error:
            raise ValueError(str(error)) from error
        return self


class SceneCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scene_id: str = Field(min_length=1, max_length=100)
    scene_name: str = Field(min_length=1, max_length=200)
    camera_id: str | None = Field(default=None, max_length=100)
    reference_width: int = Field(gt=0)
    reference_height: int = Field(gt=0)


class SceneROIAdd(BaseModel):
    model_config = ConfigDict(extra="forbid")

    roi_id: str = Field(min_length=1, max_length=100)
    created_by: str = Field(min_length=1, max_length=100)
    roi: ROIPayload


class SceneCalibrationInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    media_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    created_by: str = Field(min_length=1, max_length=100)
    rois: list[ROIPayload] = Field(min_length=2, max_length=2)

    @model_validator(mode="after")
    def require_both_regions(self) -> "SceneCalibrationInput":
        if {roi.roi_type for roi in self.rois} != set(ROIType):
            raise ValueError("calibration requires operation_area and safety_passage once each")
        return self


class SceneCalibrationCreate(SceneCalibrationInput):
    scene_name: str = Field(min_length=1, max_length=200)
    camera_id: str | None = Field(default=None, max_length=100)


class SceneCalibrationUpdate(SceneCalibrationInput):
    expected_revision: int = Field(ge=0)


class SceneCalibrationInvalidation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    expected_revision: int = Field(ge=0)
    reason: str = Field(min_length=1, max_length=300)


class AnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_id: str = Field(min_length=1, max_length=100)
    mode: AnalysisMode
    scene_id: str | None = Field(default=None, max_length=100)
    scene_revision: int | None = Field(default=None, ge=0)
    scene_view_confirmed: bool = False
    media_type: MediaType
    media_path: str | None = Field(default=None, min_length=1, max_length=1000)
    media_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    source_note: str = Field(default="", max_length=500)
    requested_risks: list[RiskID] = Field(
        default_factory=lambda: ["R1", "R2", "R3", "R4"], min_length=1, max_length=4
    )
    temporary_rois: list[ROIPayload] = Field(default_factory=list, max_length=2)

    @model_validator(mode="after")
    def validate_mode_inputs(self) -> "AnalysisRequest":
        if self.mode is not AnalysisMode.FIXED_SCENE and (
            self.scene_revision is not None or self.scene_view_confirmed
        ):
            raise ValueError("scene revision and view confirmation require fixed_scene mode")
        if self.mode is AnalysisMode.FIXED_SCENE and not self.scene_id:
            raise ValueError("fixed_scene mode requires scene_id")
        if self.mode is AnalysisMode.FIXED_SCENE and self.temporary_rois:
            raise ValueError("fixed_scene mode cannot include temporary_rois")
        if self.mode is AnalysisMode.NO_ROI and self.temporary_rois:
            raise ValueError("no_roi mode cannot include temporary_rois")
        if self.mode is AnalysisMode.TEMPORARY_UPLOAD and self.scene_id:
            raise ValueError("temporary_upload mode does not use a stored scene_id")
        if self.mode is AnalysisMode.NO_ROI and self.scene_id:
            raise ValueError("no_roi mode cannot include scene_id")
        if not self.media_id and not self.media_path:
            raise ValueError("media_id or media_path is required")
        if self.media_id and self.media_path:
            raise ValueError("provide media_id or legacy media_path, not both")
        types = [roi.roi_type for roi in self.temporary_rois]
        if len(types) != len(set(types)):
            raise ValueError("temporary ROI types cannot be duplicated")
        if len(set(self.requested_risks)) != len(self.requested_risks):
            raise ValueError("requested_risks cannot contain duplicates")
        return self

    def missing_rois_by_risk(
        self, stored_roi_types: set[ROIType] | None = None
    ) -> dict[str, list[str]]:
        if self.mode is AnalysisMode.FIXED_SCENE:
            available = stored_roi_types or set()
        elif self.mode is AnalysisMode.TEMPORARY_UPLOAD:
            available = {roi.roi_type for roi in self.temporary_rois}
        else:
            available = set()

        missing: dict[str, list[str]] = {}
        for risk_id in self.requested_risks:
            required = missing_required_rois(risk_id, available)
            if required:
                missing[risk_id] = sorted(item.value for item in required)
        return missing


class RiskEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    risk_id: RiskID
    decision: RiskDecision
    confidence: float = Field(ge=0.0, le=1.0)
    start_frame: int | None = Field(default=None, ge=0)
    end_frame: int | None = Field(default=None, ge=0)
    reason: str
    needs_human_review: bool
    rule_refs: list[str] = Field(default_factory=list)
    severity: str | None = Field(default=None, max_length=100)
    human_review: HumanReviewRecord | None = None

    @model_validator(mode="after")
    def validate_frame_range(self) -> "RiskEvent":
        if self.decision is RiskDecision.HUMAN_REVIEW and not self.needs_human_review:
            raise ValueError("human_review decision requires needs_human_review")
        if self.start_frame is not None and self.end_frame is not None:
            if self.end_frame < self.start_frame:
                raise ValueError("end_frame must be greater than or equal to start_frame")
        return self


class AnalysisResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_id: str
    status: TaskStatus
    media_id: str | None = None
    media_type: MediaType | None = None
    analysis_available: bool = False
    scene_id: str | None = None
    scene_revision: int | None = None
    scene_reference_media_id: str | None = None
    roi_versions: dict[str, str | int] = Field(default_factory=dict)
    skipped_risks: dict[str, list[str]] = Field(default_factory=dict)
    events: list[RiskEvent] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_image_events(self) -> "AnalysisResponse":
        if self.media_type is MediaType.IMAGE:
            for event in self.events:
                if event.start_frame is not None or event.end_frame is not None:
                    raise ValueError("image events must not claim video frame ranges")
                if event.risk_id in {"R3", "R4"}:
                    if event.decision is RiskDecision.CONFIRMED:
                        raise ValueError("one image cannot confirm persistent R3/R4 behaviour")
                    if (
                        event.decision in {RiskDecision.SUSPECTED, RiskDecision.HUMAN_REVIEW}
                        and not event.needs_human_review
                    ):
                        raise ValueError("image R3/R4 candidates require human review")
        return self
