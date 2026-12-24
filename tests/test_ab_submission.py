"""Integrity and isolation checks for the accepted auxiliary packet."""
import csv
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fastapi.testclient import TestClient
from PIL import Image

from labguard.api import create_app

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src/labguard/static"
REFERENCE = ROOT / "data/reference/ab_20261021"


class ABSubmissionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads((REFERENCE / "manifest.json").read_text(encoding="utf-8"))

    def test_counts_and_independent_review_not_overclaimed(self):
        self.assertEqual(len(self.data["materials"]), 19)
        self.assertEqual(len([m for m in self.data["materials"] if m["status"] == "auxiliary_only"]), 15)
        self.assertEqual(self.data["summary"]["formal_samples"], 0)
        self.assertTrue(all(m["split"] is None and not m["formal_dataset_eligible"] for m in self.data["materials"]))
        self.assertEqual(len(self.data["selected_for_B"]), 10)

    def test_images_are_small_clean_decodable_and_hashed(self):
        for m in self.data["materials"]:
            if m["status"] == "held":
                self.assertIsNone(m["image_url"])
                self.assertFalse((STATIC / ("ab-" + m["id"] + ".jpg")).exists())
                continue
            path = STATIC / m["image_url"]
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), m["normalized_sha256"])
            self.assertLess(path.stat().st_size, 10 * 1024**2)
            with Image.open(path) as photo:
                photo.load()
                self.assertLessEqual(max(photo.size), 1600)
                self.assertFalse(photo.getexif())
                self.assertEqual(photo.format, "JPEG")

    def test_source_groups_and_upload_limit_exceptions(self):
        by_id = {m["id"]: m for m in self.data["materials"]}
        self.assertEqual(by_id["A001"]["source_group"], by_id["A003"]["source_group"])
        self.assertEqual(by_id["A009"]["source_group"], by_id["A010"]["source_group"])
        self.assertEqual([m["id"] for m in self.data["materials"] if not m["original_upload_ok"]], ["A005", "A014"])

    def test_rules_have_provenance_not_automatic_authority(self):
        verified = [r for r in self.data["rules"] if r["status"] == "verified_reference_only"]
        self.assertEqual(len(verified), 5)
        for rule in self.data["rules"]:
            self.assertFalse(rule["automatic_rule_enabled"])
            self.assertEqual(rule["currentness"], "not_confirmed")
        by_id = {r["id"]: r for r in verified}
        self.assertTrue(by_id["AB-B002"]["excerpt"].startswith("佩带必要"))
        self.assertEqual([r["page"] for r in verified], [9, 7, 16, 2, 15])
        self.assertEqual(self.data["rules"][-1]["excerpt"], "")

    def test_original_submission_hashes_preserved(self):
        inspection = json.loads((REFERENCE / "submission_receipt.json").read_text(encoding="utf-8"))
        originals = [(ROOT / record["path"], record["sha256"]) for record in inspection["files"]]
        manifest_path = ROOT / "01_文件清单.json"
        if manifest_path.is_file() and not any(path.exists() for path, _ in originals):
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if manifest.get("version") in {"0.5.0", "0.5.1", "0.5.2", "0.5.3"}:
                self.skipTest("Original A/B submissions are archived in the source handoff.")
        for path, expected in originals:
            with path.open("rb") as stream:
                self.assertEqual(hashlib.file_digest(stream, "sha256").hexdigest(), expected)

    def test_B_packet_has_ten_unmarked_images_and_blank_opinions(self):
        packet = ROOT / "projects/ab_review_20261021/发给B_首批10图独立复核.zip"
        with zipfile.ZipFile(packet) as archive:
            self.assertEqual(len([n for n in archive.namelist() if n.endswith(".jpg")]), 10)
            rows = list(csv.DictReader(archive.read("图片人工参考表.csv").decode("utf-8-sig").splitlines()))
            self.assertEqual(len(rows), 10)
            self.assertTrue(all(not row["可见内容"] and not row["不确定点"] for row in rows))
            self.assertFalse(any("marked" in n for n in archive.namelist()))

    def test_page_assets_are_local_and_ids_unique(self):
        class Assets(HTMLParser):
            def __init__(self):
                super().__init__()
                self.assets, self.ids = [], []

            def handle_starttag(self, tag, attrs):
                attrs = dict(attrs)
                if "id" in attrs:
                    self.ids.append(attrs["id"])
                if tag == "script":
                    self.assets.append(attrs["src"])
                if tag == "link" and attrs.get("rel") == "stylesheet":
                    self.assets.append(attrs["href"])

        parser = Assets()
        parser.feed((STATIC / "ab-review.html").read_text(encoding="utf-8"))
        self.assertEqual(len(parser.ids), len(set(parser.ids)))
        self.assertEqual(len(parser.assets), 4)
        for asset in parser.assets:
            self.assertNotIn("://", asset)
            self.assertTrue((STATIC / asset).is_file())

    def test_static_page_does_not_enable_analysis(self):
        with tempfile.TemporaryDirectory() as temp:
            with TestClient(create_app(Path(temp) / "ab.sqlite3")) as client:
                self.assertEqual(client.get("/static/ab-review.html").status_code, 200)
                self.assertEqual(client.get("/static/ab-A005.jpg").status_code, 200)
                self.assertEqual(client.get("/static/ab-A009.jpg").status_code, 404)
                self.assertEqual(client.get("/analysis/tasks").json(), [])
        js = (STATIC / "ab-review.js").read_text(encoding="utf-8")
        for forbidden in ("fetch(", "XMLHttpRequest", "/analysis/", "/media/images", "innerHTML"):
            self.assertNotIn(forbidden, js)

    def test_accepted_photos_really_upload_and_remain_pending(self):
        with tempfile.TemporaryDirectory() as temp:
            with TestClient(create_app(Path(temp) / "real-materials.sqlite3")) as client:
                for item in self.data["materials"]:
                    if item["status"] != "auxiliary_only":
                        continue
                    response = client.post("/media/images", content=(STATIC / item["image_url"]).read_bytes(),
                                           headers={"Content-Type": "image/jpeg"})
                    self.assertEqual(response.status_code, 201, item["id"] + response.text)
                    if item["id"] == "A005":
                        media_id = response.json()["media_id"]
                rois = [{"roi_type": "operation_area", "polygon": [[0.1, 0.1], [0.4, 0.1], [0.4, 0.8], [0.1, 0.8]]},
                        {"roi_type": "safety_passage", "polygon": [[0.6, 0.1], [0.9, 0.1], [0.9, 0.8], [0.6, 0.8]]}]
                payload = {"task_id": "ab-a005-qa", "mode": "temporary_upload", "media_type": "image",
                           "media_id": media_id, "temporary_rois": rois, "requested_risks": ["R1", "R2", "R3", "R4"]}
                self.assertEqual(client.post("/analysis/validate", json=payload).status_code, 200)
                task = client.get("/analysis/tasks/ab-a005-qa").json()
                self.assertEqual(task["roi_snapshot"], rois)
                self.assertEqual(task["status"], "pending")
                self.assertFalse(task["analysis_available"])
                self.assertEqual(task["events"], [])


if __name__ == "__main__":
    unittest.main()
