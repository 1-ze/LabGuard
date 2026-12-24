import hashlib
import json
import sys
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import test_object_inference as fixtures
from PIL import Image

from labguard.clue_report import verified_frame_context


class ReportAPITests(unittest.TestCase):
    setUp = fixtures.ObjectAPITests.setUp
    tearDown = fixtures.ObjectAPITests.tearDown
    detect = fixtures.ObjectAPITests.detect

    def create_review(self, **changes):
        d = self.detect().json()
        body = {
            "detection_id": d["detection_id"],
            "decision": "needs_check",
            "reviewer": "C unit fixture",
            "opinion": "fixture opinion",
        }
        body.update(changes)
        r = self.client.post("/clues/reviews", json=body)
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()

    def test_portable_report_and_download(self):
        r = self.create_review()
        url = "/clues/reviews/" + r["review_id"] + "/report"
        result = self.client.get(url)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertIn("data:image/png;base64,", result.text)
        self.assertIn(r["review_id"], result.text)
        self.assertIn("fixture opinion", result.text)
        self.assertIn("未返回人员/手机框", result.text)
        self.assertNotIn('src="https://', result.text)
        downloaded = self.client.get(url + "?download=true")
        self.assertEqual(downloaded.text, result.text)
        self.assertIn("attachment", downloaded.headers["Content-Disposition"])
        self.assertEqual(downloaded.headers["Cache-Control"], "no-store")

    def test_full_opinion_is_escaped_and_printable(self):
        opinion = "<script>alert(1)</script>\n" + "长意见" * 600 + "THE-END"
        r = self.create_review(opinion=opinion, reviewer="<img src=x onerror=alert(1)>")
        html = self.client.get("/clues/reviews/" + r["review_id"] + "/report").text
        self.assertNotIn("<script>alert", html)
        self.assertNotIn("<img src=x", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("THE-END", html)
        self.assertNotIn("<textarea", html)

    def test_reference_snapshot_does_not_change_with_current_corpus(self):
        r = self.create_review()
        fake = {"corpus_version": "other", "results": [], "status": "test"}
        with patch("labguard.api.review_references", return_value=fake):
            restored = self.client.get("/clues/reviews/" + r["review_id"]).json()
            html = self.client.get("/clues/reviews/" + r["review_id"] + "/report").text
        self.assertEqual(restored["references"], r["references"])
        self.assertIn(r["references"]["results"][0]["excerpt"], html)

    def test_legacy_record_without_video_context(self):
        r = self.create_review()
        path = self.root / ("service-clue-reviews") / (r["review_id"] + ".json")
        r.pop("source_context")
        r.pop("source_frame_id")
        r.pop("source_note")
        path.write_text(json.dumps(r), encoding="utf-8")
        result = self.client.get("/clues/reviews/" + r["review_id"] + "/report")
        self.assertEqual(result.status_code, 200, result.text)
        self.assertIn("用户上传图片", result.text)

    def test_unknown_record_and_changed_image_do_not_export_fake_success(self):
        self.assertEqual(self.client.get("/clues/reviews/" + "f" * 32 + "/report").status_code, 404)
        r = self.create_review()
        self.app.state.image_store.path_for(self.media["media_id"]).write_bytes(b"changed")
        result = self.client.get("/clues/reviews/" + r["review_id"] + "/report")
        self.assertEqual(result.status_code, 409)

    def catalog_fixture(self):
        static = self.root / "catalog"
        static.mkdir()
        b = BytesIO()
        Image.new("RGB", (32, 24), (180, 40, 80)).save(b, format="JPEG")
        raw = b.getvalue()
        (static / "frame.jpg").write_bytes(raw)
        video = {
            "id": "V003",
            "source_page": "https://example.org/source",
            "author": "unit fixture",
            "license": "CC BY 3.0",
            "license_url": "https://creativecommons.org/licenses/by/3.0/",
            "source_group": "UNIT-VIDEO",
            "frames": [
                {
                    "id": "V003-F03",
                    "image_url": "frame.jpg",
                    "image_sha256": hashlib.sha256(raw).hexdigest(),
                    "time_seconds_approx": 21.003,
                    "clip_seconds_approx": 3.003,
                }
            ],
        }
        (static / "demo-video-data.json").write_text(
            json.dumps({"videos": [video]}), encoding="utf-8"
        )
        return static, raw

    def test_video_provenance_matches_normalized_image_and_survives_report(self):
        static, raw = self.catalog_fixture()
        media = self.client.post(
            "/media/images", content=raw, headers={"Content-Type": "image/jpeg"}
        ).json()
        d = self.client.post("/objects/detect", json={"media_id": media["media_id"]}).json()

        def verify(fid, sha):
            return verified_frame_context(fid, sha, static=static)

        with patch("labguard.api.verified_frame_context", side_effect=verify):
            r = self.client.post(
                "/clues/reviews",
                json={
                    "detection_id": d["detection_id"],
                    "source_frame_id": "V003-F03",
                    "decision": "needs_check",
                    "reviewer": "unit",
                    "opinion": "video fixture",
                },
            )
        self.assertEqual(r.status_code, 201, r.text)
        record = r.json()
        self.assertEqual(
            record["source_context"]["verified_normalized_image_sha256"], d["input_sha256"]
        )
        html = self.client.get("/clues/reviews/" + record["review_id"] + "/report").text
        self.assertIn("V003-F03", html)
        self.assertIn("21.003", html)
        self.assertEqual(
            self.client.get("/clues/reviews/" + record["review_id"]).json()["source_context"],
            record["source_context"],
        )

    def test_wrong_video_frame_or_corrupted_catalog_image_rejected(self):
        static, _raw = self.catalog_fixture()
        d = self.detect().json()
        body = {
            "detection_id": d["detection_id"],
            "source_frame_id": "V003-F03",
            "decision": "needs_check",
            "reviewer": "unit",
            "opinion": "wrong image",
        }

        def verify(fid, sha):
            return verified_frame_context(fid, sha, static=static)

        with patch("labguard.api.verified_frame_context", side_effect=verify):
            self.assertEqual(
                self.client.post("/clues/reviews", json=body).json()["detail"],
                "source_frame_image_mismatch",
            )
            body["source_frame_id"] = "V003-F99"
            self.assertEqual(
                self.client.post("/clues/reviews", json=body).json()["detail"],
                "source_frame_not_found",
            )
            body["source_frame_id"] = "V003-F03"
            (static / "frame.jpg").write_bytes(b"tampered")
            self.assertEqual(
                self.client.post("/clues/reviews", json=body).json()["detail"],
                "source_frame_integrity_mismatch",
            )

    def test_four_reference_clauses_keep_phone_gap_separate(self):
        data = self.client.get("/clues/references").json()
        self.assertEqual({r["id"] for r in data["results"]}, {"B001", "B002", "B003", "B005"})
        self.assertIn("尚未取得", data["phone_rule"])
        self.assertEqual(data["status"], "reference_only_not_violation_rules")
