"""Evidence allowlist and response contract for AI-assisted review."""

from __future__ import annotations

import re
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError

RISK_REFERENCES = {"R1": {"B001", "B002"}, "R2": {"B005"}, "R3": {"B003"}, "R4": set()}
MAX_EVENTS = 30
MAX_REQUEST_EVENTS = 12
AdviceLine = Annotated[str, Field(min_length=1, max_length=500)]
EvidenceID = Annotated[str, Field(pattern=r"^E\d{3,}$")]
ReferenceID = Annotated[str, Field(pattern=r"^B\d{3}$")]
WHOLE_JSON_FENCE = re.compile(r"```(?:json)?[ \t]*\r?\n(.+)\r?\n```[ \t]*", re.IGNORECASE | re.DOTALL)


class AdviceValidationError(ValueError):
    def __init__(self, code: str, message: str | None = None):
        super().__init__(message or code)
        self.code = code


class ReviewAdvice(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    summary: str = Field(min_length=1, max_length=2000)
    evidence_ids: list[EvidenceID] = Field(max_length=MAX_EVENTS)
    reference_ids: list[ReferenceID] = Field(max_length=20)
    uncertainties: list[AdviceLine] = Field(max_length=12)
    suggested_checks: list[AdviceLine] = Field(max_length=12)


def build_ai_context(task: dict, references: dict) -> dict:
    """Select bounded algorithm-owned text and numeric evidence from a server task."""
    if task["status"] != "completed":
        raise ValueError("task_not_completed")
    ranked = sorted(task["events"], key=lambda event: (
        event["observation_state"] != "candidate", -event["observation_count"],
    ))
    selected = ranked[:MAX_REQUEST_EVENTS]
    evidence = [
        {
            "id": event["event_id"], "risk_code": event["risk_id"],
            "observation_state": event["observation_state"],
            "region_relation": event["relation"],
            "start_seconds": event["start_seconds"], "end_seconds": event["end_seconds"],
            "supporting_samples": event["observation_count"], "visual_reason": event["reason"],
        }
        for event in selected
    ]
    wanted = {ref for event in selected for ref in RISK_REFERENCES[event["risk_id"]]}
    fragments = [
        {name: item[name] for name in ("id", "excerpt", "condition")}
        for item in references["results"] if item["id"] in wanted
    ]
    limitations = ["The evidence consists of local visual cues and requires human review."]
    if any(item["risk_code"] == "R4" for item in evidence):
        limitations.append(references["phone_rule"])
    return {
        "media_type": task["media_type"], "evidence": evidence, "references": fragments,
        "limitations": limitations, "omitted_event_count": len(task["events"]) - len(selected),
    }


def validate_ai_advice(content: str, context: dict) -> ReviewAdvice:
    if len(content) > 16_000:
        raise AdviceValidationError("response_too_large", "advice_too_large")
    content = content.strip().removeprefix("\ufeff").strip()
    match = WHOLE_JSON_FENCE.fullmatch(content)
    if match:
        content = match.group(1)
    try:
        advice = ReviewAdvice.model_validate_json(content)
    except ValidationError as error:
        issues = error.errors(include_input=False, include_context=False, include_url=False)
        if any(item["type"] == "json_invalid" for item in issues):
            raise AdviceValidationError("invalid_json") from None
        for field, code in (("evidence_ids", "invalid_evidence_ids"),
                            ("reference_ids", "invalid_reference_ids")):
            if any(item["loc"][:1] == (field,) for item in issues):
                raise AdviceValidationError(code) from None
        raise AdviceValidationError("invalid_schema") from None
    for values, available, code in (
        (advice.evidence_ids, context["evidence"], "invalid_evidence_ids"),
        (advice.reference_ids, context["references"], "invalid_reference_ids"),
    ):
        if len(values) != len(set(values)) or set(values) - {item["id"] for item in available}:
            raise AdviceValidationError(code, "advice_unknown_or_duplicate_id")
    return advice
