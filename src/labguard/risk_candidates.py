"""Local visual candidates with reproducible rules and separate human adjudication."""
from __future__ import annotations

from dataclasses import dataclass
from math import hypot

from .detection import OBSTACLE_LABELS
from .roi import polygon_area

RULE_VERSION = "local-visual-rules/1.0"
RISK_IDS = ("R1", "R2", "R3", "R4")
RULES = {
    "sampling": {
        "default_hz": 1.0,
        "window_samples": 5,
        "max_missing_samples": 1,
        "missing_frame_handling": "间隔超出两个采样周期或相邻候选位置不再关联时拆分；缺帧不生成证据。",
    },
    "R1": {
        "minimum_seconds": 2.0, "minimum_observations": 3,
        "torso_min_pixels": 24, "torso_light_low": 0.22, "torso_light_high": 0.52,
        "light_min_value": 135, "light_max_saturation": 78, "deep_shadow_max_fraction": 0.50,
        "classifier": "浅色实验服外观候选；保守地保留遮挡、逆光、深色实验服与普通白衣的歧义。",
    },
    "R2": {
        "minimum_seconds": 2.0, "minimum_observations": 3,
        "min_area_fraction": 0.007, "max_area_fraction": 0.68, "min_shape_fill": 0.26,
        "max_saturation": 78, "min_soft_variation": 0.012, "min_visual_score": 0.001,
        "edge_area_fraction": 0.08, "close_kernel_size": 9,
        "classifier": "扩散边缘及低彩度羽流候选。反光、蒸汽、雾、云层仍需人工排查。",
    },
    "R3": {
        "minimum_seconds": 3.0, "minimum_observations": 4, "minimum_overlap": 0.30,
        "stationary_motion_fraction": 0.35,
        "classifier": "选定 COCO 障碍物类别与通道多边形的框内重叠，筛除移动目标。仅人员通过属于对照。",
    },
    "R4": {
        "minimum_seconds": 2.0, "minimum_observations": 3, "minimum_phone_motion": 0.012,
        "classifier": "手机中心与操作区人员上半身位置关联。静置、手间遮挡与科研用途需人工区分。",
    },
}

OBSTACLES = frozenset(OBSTACLE_LABELS.values())


def _center(box):
    x1, y1, x2, y2 = box
    return ((x1 + x2) / 2, (y1 + y2) / 2)


def _distance(a, b):
    return hypot(a[0] - b[0], a[1] - b[1])


def _inside(point, polygon):
    x, y = point
    inside = False
    for a, b in zip(polygon, (*polygon[1:], polygon[0])):
        if (min(a[0], b[0]) <= x <= max(a[0], b[0])
                and min(a[1], b[1]) <= y <= max(a[1], b[1])
                and abs((b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0])) < 1e-9):
            return True
        if (a[1] > y) != (b[1] > y) and x < a[0] + (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]):
            inside = not inside
    return inside


def _clip_axis(polygon, axis, edge, sign):
    if not polygon:
        return []
    output = []
    previous = polygon[-1]
    previous_inside = sign * (previous[axis] - edge) >= 0
    for current in polygon:
        current_inside = sign * (current[axis] - edge) >= 0
        if current_inside != previous_inside:
            weight = (edge - previous[axis]) / (current[axis] - previous[axis])
            intersection = tuple(p + weight * (c - p) for p, c in zip(previous, current))
            output.append(intersection)
        if current_inside:
            output.append(current)
        previous, previous_inside = current, current_inside
    return output


def _overlap(box, polygon):
    """Fraction of the object rectangle covered by the ROI."""
    x1, y1, x2, y2 = box
    clipped = polygon
    for axis, edge, sign in ((0, x1, 1), (0, x2, -1), (1, y1, 1), (1, y2, -1)):
        clipped = _clip_axis(clipped, axis, edge, sign)
    return min(1.0, polygon_area(clipped) / ((x2 - x1) * (y2 - y1)))


def _iou(a, b):
    intersection = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(
        0, min(a[3], b[3]) - max(a[1], b[1])
    )
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    area_b = (b[2] - b[0]) * (b[3] - b[1])
    return intersection / (area_a + area_b - intersection)


def _observation(risk_id, state, bbox, objects, reason, **metrics):
    return {
        "risk_id": risk_id,
        "state": state,
        "bbox": list(bbox),
        "object_ids": [item["object_id"] for item in objects],
        "reason": reason,
        "metrics": metrics,
    }


def _apparel(rgb, person, persons):
    import cv2
    import numpy as np

    rules = RULES["R1"]
    height, width = rgb.shape[:2]
    box = person["bbox"]
    x1, y1, x2, y2 = box
    dx, dy = x2 - x1, y2 - y1
    torso_box = [x1 + 0.18 * dx, y1 + 0.26 * dy, x2 - 0.18 * dx, y1 + 0.66 * dy]
    tx1, ty1, tx2, ty2 = torso_box
    torso = rgb[round(ty1 * height):round(ty2 * height), round(tx1 * width):round(tx2 * width)]
    occlusion = max((_overlap(torso_box, [
        (other["bbox"][0], other["bbox"][1]), (other["bbox"][2], other["bbox"][1]),
        (other["bbox"][2], other["bbox"][3]), (other["bbox"][0], other["bbox"][3]),
    ]) for other in persons if other is not person), default=0.0)
    if min(torso.shape[:2]) < rules["torso_min_pixels"] or occlusion > 0.42 or y1 < 0.015:
        return _observation("R1", "uncertain", box, [person],
                            "上身太小、被其他人员遮挡或被画面裁切，着装不可判定。",
                            apparel="indeterminate", torso_bbox=torso_box)
    hsv = cv2.cvtColor(torso, cv2.COLOR_RGB2HSV)
    light = (hsv[:, :, 1] <= rules["light_max_saturation"]) & (hsv[:, :, 2] >= rules["light_min_value"])
    bins = np.array_split(light, 2, axis=1)
    light_ratio = float(light.mean())
    shadow_ratio = float((hsv[:, :, 2] < 45).mean())
    metrics = {"light_fraction": round(light_ratio, 3), "torso_bbox": torso_box}
    if shadow_ratio >= rules["deep_shadow_max_fraction"]:
        return _observation("R1", "uncertain", box, [person],
                            "上身大部分偏暗，光照与深色着装使实验服不可判定。",
                            apparel="indeterminate", **metrics)
    if light_ratio >= rules["torso_light_high"] and min(part.mean() for part in bins) >= 0.30:
        return _observation("R1", "clear", box, [person],
                            "上身具有连续浅色着装外观，符合浅色实验服线索，款式仍需目视核对。",
                            apparel="light_coat_like", **metrics)
    if light_ratio < rules["torso_light_low"]:
        return _observation("R1", "candidate", box, [person],
                            "操作区人员上身未见足够浅色实验服外观，需核对着装及深色工服规则。",
                            apparel="possible_no_coat", **metrics)
    return _observation("R1", "uncertain", box, [person],
                        "上身可见浅色与深色区域，普通衣物、敞开实验服与遮挡难以区分。",
                        apparel="indeterminate", **metrics)


def _smoke(rgb, objects):
    """Screen non-rigid low-chroma regions adjacent to soft luminance boundaries."""
    import cv2
    import numpy as np

    height, width = rgb.shape[:2]
    ratio = min(1.0, 380 / max(height, width))
    size = (max(1, round(width * ratio)), max(1, round(height * ratio)))
    if min(size) < 24:
        return []
    small = cv2.resize(rgb, size, interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(small, cv2.COLOR_RGB2HSV)
    gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255
    baseline = cv2.GaussianBlur(gray, (0, 0), 1.3)
    broader = cv2.GaussianBlur(gray, (0, 0), 6)
    gradient = cv2.magnitude(cv2.Sobel(baseline, cv2.CV_32F, 1, 0),
                             cv2.Sobel(baseline, cv2.CV_32F, 0, 1))
    fine = cv2.GaussianBlur(abs(gray - baseline), (0, 0), 2)
    soft_variation = cv2.GaussianBlur(abs(baseline - broader), (0, 0), 2.5)
    rules = RULES["R2"]
    soft = ((hsv[:, :, 1] <= rules["max_saturation"]) & (hsv[:, :, 2] >= 65)
            & (soft_variation >= rules["min_soft_variation"]) & (fine < 0.040) & (gradient < 0.26))
    for item in objects:
        if item["label"] in {"person", "phone"}:
            a, b, c, d = item["bbox"]
            soft[round(b * size[1]):round(d * size[1]), round(a * size[0]):round(c * size[0])] = False
    diameter = rules["close_kernel_size"]
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (diameter, diameter))
    mask = cv2.morphologyEx(soft.astype("uint8"), cv2.MORPH_CLOSE, kernel)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), dtype="uint8"))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    candidates = []
    for index in range(1, count):
        x, y, w, h, area = (int(value) for value in stats[index])
        fraction = area / (size[0] * size[1])
        fill = area / (w * h)
        if (not rules["min_area_fraction"] <= fraction <= rules["max_area_fraction"]
                or fill < rules["min_shape_fill"] or min(w, h) < 15 or max(w / h, h / w) > 5):
            continue
        if w >= 0.94 * size[0] and h >= 0.82 * size[1]:
            continue
        component = (labels[y:y + h, x:x + w] == index)
        examined = soft_variation[y:y + h, x:x + w][component]
        evidence_score = round(float(examined.mean()) * (fraction ** 0.5), 5)
        if evidence_score < rules["min_visual_score"]:
            continue
        region = [x / size[0], y / size[1], (x + w) / size[0], (y + h) / size[1]]
        if any(item["label"] in OBSTACLES and _iou(region, item["bbox"]) > 0.60 for item in objects):
            continue
        edges = sum((region[0] < 0.01, region[1] < 0.01,
                     region[2] > 0.99, region[3] > 0.99))
        ambiguous = edges >= 3 or (edges and fraction < rules["edge_area_fraction"])
        reason = ("画面边缘存在模糊的低彩度区域，范围或轮廓不足，需核查背景与反光。"
                  if ambiguous else
                  "检测到低彩度、轮廓扩散的羽流外观，需检查蒸汽、反光、云雾及背景纹理。")
        candidates.append(_observation(
            "R2", "uncertain" if ambiguous else "candidate", region, [], reason,
            region_fraction=round(fraction, 4), shape_fill=round(fill, 3),
            visual_score=evidence_score, frame_edges=edges,
        ))
    return sorted(candidates, key=lambda item: (item["state"] == "candidate",
                                                 item["metrics"]["visual_score"]), reverse=True)[:2]


def _passage(objects, polygon):
    threshold = RULES["R3"]["minimum_overlap"]
    for item in objects:
        label, box = item["label"], item["bbox"]
        if label not in OBSTACLES and label != "person":
            continue
        overlap = _overlap(box, polygon)
        if overlap < threshold:
            continue
        if label == "person":
            yield _observation(
                "R3", "clear", box, [item], "通道重叠目标为人员，人员通过不作为物品遮挡。",
                object_overlap=round(overlap, 3), object_label=label,
            )
        else:
            yield _observation(
                "R3", "candidate", box, [item], "检测到与通道多边形重叠的物体，需核查是否妨碍通行。",
                object_overlap=round(overlap, 3), object_label=label,
            )


def _phones(objects, persons, operation):
    for phone in (item for item in objects if item["label"] == "phone"):
        box = phone["bbox"]
        px, py = _center(box)
        if not _inside((px, py), operation):
            continue
        associations = []
        for person in persons:
            x1, y1, x2, y2 = person["bbox"]
            dx, dy = x2 - x1, y2 - y1
            horizontal, vertical = abs(px - (x1 + x2) * 0.5) / dx, (py - y1) / dy
            max_horizontal = 0.54 if vertical < 0.0 else 0.76
            if horizontal <= max_horizontal and -0.18 <= vertical <= 0.75:
                associations.append((horizontal + abs(vertical - 0.42) * 0.5, person))
        associations.sort(key=lambda pair: pair[0])
        if not associations:
            yield _observation(
                "R4", "clear", box, [phone], "操作区检测到手机，未观察到与操作区人员的上半身关联。",
                relation="unassociated_phone", rule_applicability="requires_human_review",
            )
            continue
        if len(associations) > 1 and associations[1][0] - associations[0][0] <= 0.10:
            yield _observation(
                "R4", "uncertain", box, [phone, associations[0][1], associations[1][1]],
                "手机邻近多名人员，归属与使用状态需人工核对。",
                relation="ambiguous_person", rule_applicability="requires_human_review",
            )
            continue
        person = associations[0][1]
        yield _observation(
            "R4", "candidate", box, [phone, person],
            "手机邻近操作区人员的上半身，需核对是否持用及其用途。",
            relation="near_person", person_bbox=person["bbox"], rule_applicability="requires_human_review",
        )


def inspect_frame(rgb, objects, rois, *, requested_risks=RISK_IDS):
    """Return candidate, uncertain and contextual observations for one RGB image."""
    polygons = {}
    for roi in rois:
        if hasattr(roi, "model_dump"):
            roi = roi.model_dump(mode="json")
        polygons[roi["roi_type"]] = roi["polygon"]
    operation = polygons.get("operation_area")
    passage = polygons.get("safety_passage")
    all_people = [item for item in objects if item["label"] == "person"]
    operation_people = [
        item for item in all_people
        if operation and (_inside(_center(item["bbox"]), operation)
                          or _inside((_center(item["bbox"])[0], item["bbox"][3]), operation))
    ]
    observations = []
    if "R1" in requested_risks and operation:
        observations.extend(_apparel(rgb, item, all_people) for item in operation_people)
    if "R2" in requested_risks:
        observations.extend(_smoke(rgb, objects))
    if "R3" in requested_risks and passage:
        observations.extend(_passage(objects, passage))
    if "R4" in requested_risks and operation:
        observations.extend(_phones(objects, operation_people, operation))
    return observations


@dataclass(frozen=True)
class _Seen:
    frame_id: str
    time: float | None
    frame_index: int | None
    observation: dict


def _matching_score(previous, current):
    if (previous["risk_id"], previous["state"]) != (current["risk_id"], current["state"]):
        return 0.0
    if previous["metrics"].get("object_label") != current["metrics"].get("object_label"):
        return 0.0
    if previous["metrics"].get("relation") != current["metrics"].get("relation"):
        return 0.0
    old_box, new_box = previous["bbox"], current["bbox"]
    overlap = _iou(old_box, new_box)
    if current["risk_id"] == "R4" and current["state"] == "candidate":
        old_person = previous["metrics"]["person_bbox"]
        new_person = current["metrics"]["person_bbox"]
        person_overlap = _iou(old_person, new_person)
        if person_overlap < 0.35:
            return 0.0
        max_phone_distance = min(0.12, (new_person[2] - new_person[0]) * 0.50)
        if _distance(_center(old_box), _center(new_box)) <= max_phone_distance:
            return max(overlap, person_overlap * 0.80)
    return overlap if overlap >= 0.20 else 0.0


def _tracks(frames, sample_hz):
    tracks = []
    live = []
    missing = RULES["sampling"]["max_missing_samples"]
    for frame in sorted(frames, key=lambda item: item["time_seconds"]):
        time = float(frame["time_seconds"])
        live = [track for track in live if time - track[-1].time <= (missing + 1.10) / sample_hz]
        observations = [obs for obs in frame["observations"] if obs["state"] != "clear"]
        scores = sorted(
            ((_matching_score(track[-1].observation, obs), track_index, obs_index)
             for track_index, track in enumerate(live) for obs_index, obs in enumerate(observations)),
            reverse=True,
        )
        used_tracks, used_observations = set(), set()
        for score, track_index, obs_index in scores:
            if score <= 0:
                break
            if track_index in used_tracks or obs_index in used_observations:
                continue
            live[track_index].append(_Seen(frame["frame_id"], time, frame.get("frame_index"),
                                           observations[obs_index]))
            used_tracks.add(track_index)
            used_observations.add(obs_index)
        for index, obs in enumerate(observations):
            if index not in used_observations:
                track = [_Seen(frame["frame_id"], time, frame.get("frame_index"), obs)]
                tracks.append(track)
                live.append(track)
    return tracks


def _motion(track):
    centers = [_center(item.observation["bbox"]) for item in track]
    return max((_distance(a, b) for a in centers for b in centers), default=0.0)


def _persistent_windows(track, sample_hz):
    rules = RULES[track[0].observation["risk_id"]]
    duration = rules["minimum_seconds"] - 0.15 / sample_hz
    window_seconds = max(
        (RULES["sampling"]["window_samples"] - 0.9) / sample_hz,
        rules["minimum_seconds"] + 1.1 / sample_hz,
    )
    for index, start in enumerate(track):
        for end in range(index + rules["minimum_observations"] - 1, len(track)):
            elapsed = track[end].time - start.time
            if elapsed > window_seconds:
                break
            if elapsed >= duration:
                yield track[index:end + 1]


def _window_motion(risk_id, window):
    motion = _motion(window)
    if risk_id == "R4":
        return motion >= RULES["R4"]["minimum_phone_motion"], motion
    box = window[len(window) // 2].observation["bbox"]
    scale = hypot(box[2] - box[0], box[3] - box[1])
    return motion <= RULES["R3"]["stationary_motion_fraction"] * scale, motion


def _event(track, media_type, sample_hz):
    first, last = track[0], track[-1]
    observation = track[0].observation
    risk_id = observation["risk_id"]
    video = media_type == "video"
    windows = (list(_persistent_windows(track, sample_hz))
               if video and observation["state"] == "candidate" else [])
    persistent = bool(windows)
    duration = round(last.time - first.time, 3) if video else None
    decision = "suspected" if persistent else "human_review"
    relation = observation["metrics"].get("relation")
    reasoning = observation["reason"]
    selected_window = None
    motion = None
    if persistent and risk_id in {"R3", "R4"}:
        ranked = [(window, *_window_motion(risk_id, window)) for window in windows]
        selected_window, matches, motion = max(ranked, key=lambda item: (item[1], len(item[0])))
        if risk_id == "R3":
            if matches:
                relation = "stationary_obstacle"
                reasoning = "物体在已观察窗口内与通道持续重叠且位置变化小，需检查是否仍可通行。"
            else:
                decision = "human_review"
                relation = "moving_obstacle"
                reasoning = "物体在通道内位置有明显变化，需区分正在移动的物体与固定遮挡。"
        elif matches:
            relation = "possible_handling"
            reasoning = "观察到手机与人员持续邻近且手机位置变化，需核对是否实际持用及科研用途。"
        else:
            decision = "human_review"
            relation = "possible_static_phone"
            reasoning = "手机与人员位置持续邻近，手机轨迹近似静止，需区分桌面静置与持用。"
    if persistent and selected_window is None:
        selected_window = max(windows, key=len)
    representative_window = selected_window or track
    representative = representative_window[len(representative_window) // 2]
    observation = representative.observation
    if video and not persistent:
        reasoning += " 时序证据不足，需查看相邻时间点。"
    return {
        "risk_id": risk_id,
        "observation_state": observation["state"],
        "decision": decision,
        "reason": reasoning,
        "evidence_ids": list(dict.fromkeys(item.frame_id for item in track)),
        "representative_frame_id": representative.frame_id,
        "bbox": observation["bbox"],
        "start_frame": first.frame_index if video else None,
        "end_frame": last.frame_index if video else None,
        "start_seconds": first.time if video else None,
        "end_seconds": last.time if video else None,
        "observed_seconds": duration,
        "rule_window_start_seconds": selected_window[0].time if selected_window else None,
        "rule_window_end_seconds": selected_window[-1].time if selected_window else None,
        "observation_count": len(track),
        "needs_human_review": True,
        "rule_refs": [],
        "rule_version": RULE_VERSION,
        "rule_applicability": "requires_human_review",
        "relation": relation,
        "center_displacement": round(motion, 4) if motion is not None else None,
    }


def merge_observations(frames, *, media_type, sample_hz=1.0):
    """Associate successive frame evidence into visually continuous candidates."""
    if media_type not in {"image", "video"} or not 0 < sample_hz <= 60:
        raise ValueError("invalid media type or sampling rate")
    if media_type == "video":
        tracks = _tracks(frames, sample_hz)
    else:
        tracks = [[_Seen(frame["frame_id"], None, None, obs)]
                  for frame in frames for obs in frame["observations"] if obs["state"] != "clear"]
    return [{"event_id": f"E{index:03d}", **_event(track, media_type, sample_hz)}
            for index, track in enumerate(tracks, 1)]

