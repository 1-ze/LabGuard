import sys
import hashlib
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from fastapi.testclient import TestClient
from labguard.api import create_app
from labguard.knowledge import load_pilot, pilot_image_path, search_references


class KnowledgeTests(unittest.TestCase):
    def test_corpus_has_sources_and_no_formal_data_claim(self):
        data = load_pilot()
        self.assertEqual(len(data["visuals"]), 6)
        self.assertEqual(len(data["clauses"]), 6)
        self.assertFalse(data["model_inference_available"])
        for clause in data["clauses"]:
            self.assertTrue(clause["verified_excerpt"])
            self.assertFalse(clause["reviewed_for_target_scene"])
            self.assertTrue(clause["source_url"].startswith("https://"))
            self.assertEqual(len(clause["source_sha256"]), 64)

    def test_retrieves_chemistry_passage(self):
        result = search_references("门口堆纸箱挡住通道怎么办")
        self.assertEqual(result["results"][0]["id"], "REF-C001")
        self.assertEqual(result["status"], "reference_matches")
        self.assertNotIn("decision", result)

    def test_liquid_nitrogen_scope_retained(self):
        result = search_references("液氮作业长袖实验服")
        self.assertEqual(result["results"][0]["id"], "REF-C003")
        self.assertIn("液氮", result["results"][0]["condition"])

    def test_phone_rule_refused(self):
        for query in ["操作区能用手机吗", "phone use", "实验室玩游戏"]:
            self.assertEqual(search_references(query)["results"], [])

    def test_unrelated_and_smoke_are_not_fabricated(self):
        for query in ["今天天气怎么样", "烟雾和蒸汽怎么判定"]:
            self.assertEqual(search_references(query)["status"], "not_found")

    def test_no_cross_school_fallback(self):
        self.assertEqual(search_references("发现安全隐患向谁报告", "chemistry")["results"], [])
        result = search_references("发现安全隐患向谁报告", "biology")
        self.assertEqual(result["results"][0]["id"], "REF-B003")
        self.assertEqual(result["results"][0]["scope"], "biology")

    def test_limits_and_scopes(self):
        for args in [("", "chemistry", 3), ("x"*201,"chemistry",3),("通道","other",3),("通道","all",6)]:
            with self.assertRaises(ValueError):
                search_references(*args)

    def test_image_allowlist(self):
        self.assertTrue(pilot_image_path("P003").is_file())
        for image_id in ["P999", "../labguard.sqlite3", "P003.png", "p003"]:
            self.assertIsNone(pilot_image_path(image_id))

    def test_image_hashes_and_metadata_removal(self):
        from PIL import Image
        for item in load_pilot()["visuals"]:
            path = pilot_image_path(item["id"])
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), item["normalized_sha256"])
            self.assertIsNone(item["split"])
            self.assertEqual(item["status"], "auxiliary_pilot_not_formal_dataset")
            with Image.open(path) as image:
                self.assertEqual(len(image.getexif()), 0)
                self.assertNotIn("exif", image.info)

    def test_source_hashes_and_exact_excerpt_spans(self):
        directory = Path(__file__).resolve().parents[1] / "data/raw/pilot_20261020/documents"
        for clause in load_pilot()["clauses"]:
            source = directory / clause["source_key"]
            self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), clause["source_sha256"])
            text = source.with_name(source.name + ".txt").read_text(encoding="utf-8")
            self.assertTrue(clause["excerpt"] in text, "unsupported excerpt: " + clause["id"])

    def test_api_boundaries_and_no_task_side_effect(self):
        with tempfile.TemporaryDirectory() as temp:
            database = Path(temp) / "test.sqlite3"
            with TestClient(create_app(database)) as client:
                self.assertEqual(client.get("/resources/pilot").status_code, 200)
                result = client.get("/knowledge/search", params={"q":"安全通道"}).json()
                self.assertEqual(result["results"][0]["id"],"REF-C001")
                for params in [{"q":" "},{"q":"x"*201},{"q":"通道","scope":"bad"},{"q":"通道","limit":6}]:
                    self.assertEqual(client.get("/knowledge/search",params=params).status_code,422)
                photo = client.get("/resources/pilot/images/P003")
                self.assertEqual(photo.status_code,200)
                self.assertEqual(photo.headers["x-content-type-options"],"nosniff")
                self.assertEqual(client.get("/resources/pilot/images/P999").status_code,404)
                import sqlite3
                with closing(sqlite3.connect(database)) as connection:
                    self.assertEqual(connection.execute("SELECT COUNT(*) FROM analysis_task").fetchone()[0],0)
                    self.assertEqual(connection.execute("SELECT COUNT(*) FROM media_asset").fetchone()[0],0)

    def test_missing_reference_does_not_break_upload_capabilities(self):
        with tempfile.TemporaryDirectory() as temp, TestClient(create_app(Path(temp)/"x.sqlite3")) as client:
            with patch("labguard.api.load_pilot", side_effect=OSError("missing")):
                self.assertEqual(client.get("/resources/pilot").status_code,503)
                self.assertTrue(client.get("/capabilities").json()["image_upload"])


if __name__ == "__main__":
    unittest.main()
