"""Fixed-threshold object matching. Counts are not risk-classification metrics."""

import math


def iou(a, b):
    for box in (a, b):
        if len(box) != 4 or not all(math.isfinite(x) and 0 <= x <= 1 for x in box):
            raise ValueError("expected finite normalized xyxy")
        if box[0] >= box[2] or box[1] >= box[3]:
            raise ValueError("positive box area required")
    inter = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    area = lambda x: (x[2] - x[0]) * (x[3] - x[1])
    return inter / (area(a) + area(b) - inter)


def metrics(tp, fp, fn):
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
        "f1": 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None,
    }


def match_image(reference, predictions, threshold=0.5):
    """Score-ordered greedy matching, regular targets before ignored targets.

    Ignore is an explicitly annotated object box, not a guessed image region.
    A duplicate on an already matched regular target remains FP.
    """
    if threshold != 0.5:
        raise ValueError("course protocol fixes IoU threshold at 0.5")
    for item in [*reference, *predictions]:
        if item["label"] not in {"person", "phone"}:
            raise ValueError("only person and phone are evaluated")
        iou(item["bbox"], item["bbox"])
    for p in predictions:
        if not math.isfinite(p["score"]) or not 0 <= p["score"] <= 1:
            raise ValueError("invalid score")
    regular = [(i, r) for i, r in enumerate(reference) if not r.get("ignore", False)]
    ignored = [r for r in reference if r.get("ignore", False)]
    used = set()
    details = []
    counts = {label: [0, 0, 0] for label in ("person", "phone")}
    for index, p in sorted(enumerate(predictions), key=lambda x: (-x[1]["score"], x[0])):
        same = [(i, r, iou(p["bbox"], r["bbox"])) for i, r in regular if p["label"] == r["label"]]
        candidates = [x for x in same if x[0] not in used and x[2] >= threshold]
        if candidates:
            matched = max(candidates, key=lambda x: (x[2], -x[0]))
            used.add(matched[0])
            counts[p["label"]][0] += 1
            details.append(
                {
                    "prediction_index": index,
                    "status": "TP",
                    "reference_index": matched[0],
                    "iou": matched[2],
                }
            )
        elif not any(x[2] >= threshold for x in same) and any(
            p["label"] == r["label"] and iou(p["bbox"], r["bbox"]) >= threshold for r in ignored
        ):
            details.append({"prediction_index": index, "status": "ignored"})
        else:
            counts[p["label"]][1] += 1
            details.append({"prediction_index": index, "status": "FP"})
    missing = []
    for i, r in regular:
        if i not in used:
            counts[r["label"]][2] += 1
            missing.append(i)
    return {
        "classes": {label: metrics(*value) for label, value in counts.items()},
        "matches": details,
        "unmatched_reference_indices": missing,
    }


def evaluate_frozen(reference, predictions):
    """Reject preliminary references, unknown images and mismatched image bytes."""
    if reference.get("status") != "frozen" or not all(
        reference.get(k) for k in ("reviewed_by", "frozen_at", "annotation_policy")
    ):
        raise ValueError("independent review and frozen reference required")
    images = reference["images"]
    if not images:
        raise ValueError("empty evaluation set")
    ids = [r["id"] for r in images]
    pids = [r["id"] for r in predictions]
    if len(ids) != len(set(ids)) or len(pids) != len(set(pids)) or set(ids) != set(pids):
        raise ValueError("predictions must cover each reference image exactly once")
    if {r["source_group"] for r in images} & set(reference["development_source_groups"]):
        raise ValueError("development and test source groups overlap")
    totals = {label: [0, 0, 0] for label in ("person", "phone")}
    results = []
    for image in images:
        pred = next(p for p in predictions if p["id"] == image["id"])
        if not image["image_sha256"] or image["image_sha256"] != pred["image_sha256"]:
            raise ValueError("prediction image hash mismatch")
        result = match_image(image["objects"], pred["detections"])
        results.append({"id": image["id"], **result})
        for label, values in totals.items():
            for i, key in enumerate(("tp", "fp", "fn")):
                values[i] += result["classes"][label][key]
    return {
        "kind": "frozen_object_evaluation",
        "iou_threshold": 0.5,
        "image_count": len(images),
        "classes": {k: metrics(*v) for k, v in totals.items()},
        "images": results,
        "risk_metrics_available": False,
        "note": "Micro-aggregated object counts; null means not applicable. Not risk accuracy.",
    }
