"""Run the frozen course case set through the same local detector and rules as the site."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from labguard.deepseek_vision import (  # noqa: E402
    VISION_RULES,
    VISION_RULE_VERSION,
    DeepSeekVisionAnalyzer,
    load_vision_model_config,
    merge_vision_observations,
)
from labguard.detection import LocalObjectDetector  # noqa: E402
from labguard.evaluation import evaluate_frozen, iou, metrics  # noqa: E402
from labguard.media import prepare_image  # noqa: E402
from labguard.risk_candidates import RISK_IDS, RULE_VERSION, RULES, inspect_frame, merge_observations  # noqa: E402
from labguard.roi import ROIType, missing_required_rois  # noqa: E402
from labguard.task_runner import MODEL_PATH, _image_sample  # noqa: E402
from labguard.video import SAMPLE_HZ, iter_samples  # noqa: E402

IMAGE_IOU = 0.30
VIDEO_IOU = 0.30


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def checked_cases(fixture):
    reference_path = fixture / "reference.json"
    reference_digest = digest(reference_path)
    if reference_digest != (fixture / "reference.sha256").read_text().split()[0]:
        raise ValueError("reference.json differs from the frozen reference hash")
    reference = json.loads(reference_path.read_bytes())
    sources = json.loads((fixture / "sources.json").read_bytes())
    cases = reference["cases"]
    if reference["status"] != "frozen" or not cases:
        raise ValueError("a frozen nonempty reference is required")
    if len({case["id"] for case in cases}) != len(cases):
        raise ValueError("duplicate reference ids")
    dev = set(reference["development_source_groups"])
    if dev & {case["source_group"] for case in cases if case["split"] == "test"}:
        raise ValueError("a development source group overlaps the test set")
    for case in cases:
        if case["source_group"] not in sources:
            raise ValueError(f"missing sample attribution: {case['id']}")
        if case["risk_id"] not in RISK_IDS or case["split"] not in {"test", "diagnostic"}:
            raise ValueError(f"invalid class or sample split: {case['id']}")
        if case["expected"] not in {"positive", "negative", "uncertain"}:
            raise ValueError(f"invalid case annotation: {case['id']}")
        asset = (fixture / case["file"]).resolve()
        if not asset.is_relative_to(fixture) or digest(asset) != case["sha256"]:
            raise ValueError(f"sample differs from the frozen reference: {case['id']}")
    return reference, reference_digest


def predict(case, path, detector):
    video = case["media_type"] == "video"
    if video:
        samples = iter_samples(path)
    else:
        content_type = "image/png" if path.suffix == ".png" else "image/jpeg"
        image = prepare_image(path.read_bytes(), content_type)
        still, _ = _image_sample(image.data)
        samples = (still,)

    risk_id = case["risk_id"]
    rois = case["rois"]
    missing = missing_required_rois(risk_id, {ROIType(roi["roi_type"]) for roi in rois})
    requested = [] if missing else [risk_id]
    frames = []
    use_deepseek = hasattr(detector, "analyze_frame")
    for index, sample in enumerate(samples, start=1):
        if use_deepseek:
            raw = detector.analyze_frame(sample.rgb, rois, requested_risks=requested)
            observations = raw["observations"]
            frame_entry = {
                "frame_id": f"F{index:04d}",
                "frame_index": sample.frame_index,
                "time_seconds": sample.time_seconds if video else None,
                "detections": raw["detections"],
                "observations": observations,
                "model": raw["model"],
            }
        else:
            raw = detector.detect_rgb(sample.rgb, include_obstacles=risk_id == "R3" and not missing)
            observations = inspect_frame(sample.rgb, raw["detections"], rois, requested_risks=requested)
            frame_entry = {
                "frame_id": f"F{index:04d}",
                "frame_index": sample.frame_index,
                "time_seconds": sample.time_seconds if video else None,
                "detections": raw["detections"],
                "observations": observations,
            }
        frames.append(frame_entry)
    events = (
        merge_vision_observations(frames, media_type=case["media_type"], sample_hz=SAMPLE_HZ)
        if use_deepseek
        else merge_observations(frames, media_type=case["media_type"], sample_hz=SAMPLE_HZ)
    )
    return {
        "id": case["id"],
        "source_group": case["source_group"],
        "sha256": case["sha256"],
        "frames": frames,
        "omitted_missing_roi": bool(missing),
        "events": events,
    }


def temporal_iou(reference, event):
    ref_start, ref_end = reference
    start, end = event["start_seconds"], event["end_seconds"]
    overlap = max(min(end, ref_end) - max(start, ref_start), 0)
    return overlap / (max(end, ref_end) - min(start, ref_start))


def compare(case, prediction):
    video = case["media_type"] == "video"
    flags = [
        event for event in prediction["events"]
        if (event["decision"] == "suspected" if video else event["observation_state"] == "candidate")
    ]
    scores = []
    for event in flags:
        if case["reference_box"] is not None:
            score = iou(case["reference_box"], event["bbox"])
        elif case["reference_seconds"] is not None:
            score = temporal_iou(case["reference_seconds"], event)
        else:
            score = 1.0
        scores.append((score, event["event_id"]))
    threshold = VIDEO_IOU if video else IMAGE_IOU
    matched = max(scores, default=(0.0, None))
    expected = case["expected"]
    if expected == "uncertain":
        outcome = "uncertain"
    elif expected == "negative":
        outcome = "FP" if flags else "TN"
    else:
        outcome = "TP" if matched[0] >= threshold else "FN"
    return {
        "id": case["id"], "risk_id": case["risk_id"], "source_group": case["source_group"],
        "split": case["split"], "domain": case["domain"], "expected": expected,
        "outcome": outcome,
        "eligible_candidate_ids": [event["event_id"] for event in flags],
        "best_overlap": round(matched[0], 4) if case["reference_box"] or case["reference_seconds"] else None,
        "matched_event_id": matched[1] if expected == "positive" and outcome == "TP" else None,
        "total_event_count": len(prediction["events"]),
        "review_requested": bool(prediction["events"] or prediction["omitted_missing_roi"]),
        "omitted_missing_roi": prediction["omitted_missing_roi"],
    }


def compare_objects(reference, predictions):
    images = []
    selected = []
    for case, prediction in zip(reference["cases"], predictions, strict=True):
        if case["object_reference"] is None:
            continue
        images.append({
            "id": case["id"], "image_sha256": case["sha256"], "source_group": case["source_group"],
            "objects": case["object_reference"],
        })
        selected.append({
            "id": case["id"], "image_sha256": prediction["sha256"],
            "detections": [item for item in prediction["frames"][0]["detections"] if
                           item["label"] in {"person", "phone"}],
        })
    return evaluate_frozen({**reference, "images": images}, selected)


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                    encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=ROOT / "data" / "acceptance_eval")
    parser.add_argument("--output", type=Path, required=True, help="directory for this run")
    parser.add_argument(
        "--backend",
        choices=("deepseek", "yolo"),
        default=None,
        help="vision model backend (default: LABGUARD_VISION_BACKEND or deepseek)",
    )
    args = parser.parse_args()
    fixture = args.fixture.resolve()
    reference, reference_digest = checked_cases(fixture)

    vision_config = load_vision_model_config(ROOT)
    backend = args.backend or vision_config.backend
    if backend == "deepseek":
        if not vision_config.targets:
            raise SystemExit(
                "Missing DeepSeek API key. Configure DEEPSEEK_SDU_API_KEY and/or "
                "DEEPSEEK_OFFICIAL_API_KEY in environment or .env before running evaluation."
            )
        detector = DeepSeekVisionAnalyzer(vision_config)
        rule_version = VISION_RULE_VERSION
        rules_payload = VISION_RULES
        rule_source = ROOT / "src" / "labguard" / "deepseek_vision.py"
    else:
        detector = LocalObjectDetector(MODEL_PATH)
        rule_version = RULE_VERSION
        rules_payload = RULES
        rule_source = ROOT / "src" / "labguard" / "risk_candidates.py"

    predictions = []
    for case in reference["cases"]:
        predictions.append(predict(case, fixture / case["file"], detector))
        print(f"{case['id']}: {len(predictions[-1]['frames'])} samples", flush=True)
    scores = [compare(case, pred) for case, pred in zip(reference["cases"], predictions, strict=True)]
    by_risk = {}
    for risk_id in RISK_IDS:
        rows = [row for row in scores if row["risk_id"] == risk_id and row["split"] == "test"]
        counts = Counter(row["outcome"] for row in rows)
        by_risk[risk_id] = {
            "test_cases": len(rows),
            "test_source_groups": len({row["source_group"] for row in rows}),
            **metrics(counts["TP"], counts["FP"], counts["FN"]),
            "tn": counts["TN"],
            "uncertain": counts["uncertain"],
            "uncertain_with_review": sum(row["outcome"] == "uncertain" and row["review_requested"]
                                         for row in rows),
        }
    args.output.mkdir(parents=True, exist_ok=True)
    write_json(args.output / "predictions.json", {
        "model": detector.metadata, "rule_version": rule_version, "rules": rules_payload,
        "rule_sha256": digest(rule_source),
        "reference_sha256": reference_digest, "cases": predictions,
    })
    write_json(args.output / "metrics.json", {
        "reference_sha256": reference_digest,
        "predictions_sha256": digest(args.output / "predictions.json"),
        "image_iou_threshold": IMAGE_IOU, "video_iou_threshold": VIDEO_IOU,
        "scoring_unit": "one class-specific visible cue case per image or clip",
        "test_source_groups": sorted({row["source_group"] for row in scores if row["split"] == "test"}),
        "risks": by_risk, "cases": scores, "objects": compare_objects(reference, predictions),
    })


if __name__ == "__main__":
    main()
