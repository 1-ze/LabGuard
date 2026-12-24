"""Exercise the packaged local review flow with a fresh database and no network."""

from __future__ import annotations

import hashlib
import os
import re
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fastapi.testclient import TestClient  # noqa: E402
from labguard.api import create_app  # noqa: E402

STATIC = ROOT / "src/labguard/static"
ORIGIN = "http://127.0.0.1"
ROIS = [
    {
        "roi_type": name,
        "polygon": [[0.01, 0.01], [0.99, 0.01], [0.99, 0.99], [0.01, 0.99]],
    }
    for name in ("operation_area", "safety_passage")
]


def checked(response, status: int = 200):
    if response.status_code != status:
        raise AssertionError(
            f"{response.request.method} {response.request.url.path}: "
            f"expected {status}, got {response.status_code} ({response.text[:200]})"
        )
    return response


def analyze(client, task_id: str, filename: str, media_type: str):
    section, mime = ("images", "image/jpeg") if media_type == "image" else ("videos", "video/mp4")
    asset = checked(client.post(
        f"/media/{section}", content=(STATIC / filename).read_bytes(),
        headers={"Content-Type": mime},
    ), 201).json()
    payload = {
        "task_id": task_id, "media_type": media_type, "media_id": asset["media_id"],
        "source_note": f"Packaged demo input: {filename}",
    }
    if media_type == "video":
        scene = checked(client.post("/scenes/calibrations", json={
            "scene_name": "Release verification scene", "created_by": "Release verification",
            "media_id": asset["calibration_media_id"], "rois": ROIS,
        }), 201).json()
        payload.update(
            mode="fixed_scene", scene_id=scene["scene_id"],
            scene_revision=scene["calibration_revision"], scene_view_confirmed=True,
        )
    else:
        payload.update(mode="temporary_upload", temporary_rois=ROIS)
    checked(client.post("/analysis/tasks", json=payload), 202)
    route = f"/analysis/tasks/{task_id}"
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        task = checked(client.get(route)).json()
        if task["status"] == "completed":
            break
        if task["status"] == "failed":
            raise AssertionError(f"{task_id}: {task['error_code']}")
        time.sleep(0.1)
    else:
        raise TimeoutError(task_id)

    assert {row["roi_type"]: row["polygon"] for row in task["roi_snapshot"]} == {
        row["roi_type"]: row["polygon"] for row in ROIS
    }
    assert task["frames"] and task["progress_completed"] == len(task["frames"])
    assert task["events"], f"{task_id}: candidate events missing"
    for frame in task["frames"]:
        assert frame["model"]["provider"] == "CPUExecutionProvider"
        content = checked(client.get(frame["preview_url"])).content
        assert content.startswith(b"\x89PNG\r\n\x1a\n")
        assert hashlib.sha256(content).hexdigest() == frame["sha256"]
    assert any(frame["detections"] for frame in task["frames"])
    return task


def verify_fallback(client, task, simulated_timeout: bool) -> dict:
    url = f"/analysis/tasks/{task['task_id']}/ai-review"
    if not simulated_timeout:
        result = checked(client.post(url, json={})).json()
        assert result["status"] == "not_configured" and not result["configured"]
        return result

    settings = {
        "DEEPSEEK_API_URL": "http://127.0.0.1:1",
        "DEEPSEEK_API_KEY": "release-verification-placeholder",
        "DEEPSEEK_MODEL": "deepseek-flash",
    }
    with patch.dict(os.environ, settings), patch("labguard.ai_provider.build_opener") as opener:
        opener.return_value.open.side_effect = TimeoutError("simulated provider timeout")
        result = checked(client.post(url, json={})).json()
        opener.return_value.open.assert_called_once()
        assert result["status"] == "failed" and result["error_code"] == "upstream_timeout"
        assert checked(client.get(url)).json() == result
    return result


def review_and_export(client, task, expected_ai_status: str) -> dict:
    route = f"/analysis/tasks/{task['task_id']}"
    event_id = task["events"][0]["event_id"]
    review = checked(client.put(route + "/review", json={
        "revision": 0,
        "reviewer": "Release verification",
        "notes": "Evidence reviewed after AI fallback.",
        "decisions": {event_id: {"decision": "uncertain"}},
    })).json()
    assert review["revision"] == 1 and review["decisions"][event_id]["decision"] == "uncertain"
    html = checked(client.get(route + "/report.html")).content
    assert b"data:image/jpeg;base64," in html and task["task_id"].encode() in html
    pdf = checked(client.get(route + "/report.pdf")).content
    page_count = len(re.findall(rb"/Type\s*/Page\b", pdf))
    assert pdf.startswith(b"%PDF-") and page_count >= (2 if task["media_type"] == "video" else 1)
    report = checked(client.get(route + "/report.json")).json()
    assert report["task"] == task and report["review"] == review
    assert report["ai_review"]["status"] == expected_ai_status
    print(f"{task['task_id']}: {len(task['frames'])} frames, {len(task['events'])} events, "
          f"{page_count} PDF pages, AI {expected_ai_status}")
    return review


def main() -> None:
    disabled = {"DEEPSEEK_API_KEY": "", "DEEPSEEK_API_URL": ""}
    with TemporaryDirectory(prefix="labguard-release-check-") as folder, patch.dict(os.environ, disabled):
        database = Path(folder) / "release-check.sqlite3"
        with TestClient(create_app(database), base_url=ORIGIN) as client:
            health = checked(client.get("/health")).json()
            assert health["status"] == "ok"
            print(f"LabGuard {health['version']}")
            image = analyze(client, "QA-IMAGE", "ab-A006.jpg", "image")
            video = analyze(client, "QA-VIDEO", "sprint-v003.mp4", "video")
            assert len(image["frames"]) == 1
            timestamps = [frame["time_seconds"] for frame in video["frames"]]
            assert len(timestamps) >= 10 and timestamps == sorted(set(timestamps))
            assert timestamps[:3] == [0.0, 1.001001, 2.002002], timestamps
            assert any(len(event["evidence_ids"]) > 1 for event in video["events"])
            reviews = []
            for task, timeout in ((image, False), (video, True)):
                advice = verify_fallback(client, task, timeout)
                reviews.append(review_and_export(client, task, advice["status"]))

        with TestClient(create_app(database), base_url=ORIGIN) as client:
            for task, review in zip((image, video), reviews):
                route = f"/analysis/tasks/{task['task_id']}"
                assert checked(client.get(route)).json() == task
                assert checked(client.get(route + "/review")).json() == review
            saved = checked(client.get("/analysis/tasks/QA-VIDEO/report.json")).json()
            assert saved["ai_review"]["error_code"] == "upstream_timeout"
        print("Verified actual video timestamps, frame evidence, local fallback, exports, and restart.")


if __name__ == "__main__":
    main()
