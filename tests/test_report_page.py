"""The reporting UI must not change model availability or old upload flows."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fastapi.testclient import TestClient  # noqa: E402

from labguard.api import create_app  # noqa: E402


class ReportPageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.context = TestClient(create_app(Path(self.temp.name) / "report.sqlite3"))
        self.client = self.context.__enter__()

    def tearDown(self):
        self.context.__exit__(None, None, None)
        self.temp.cleanup()

    def test_report_and_assets(self):
        response = self.client.get("/report")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(str(response.url).endswith("/static/report.html"))
        for marker in ("资料接收", "示意案例", "非模型输出", "空结果不代表安全", "未接入"):
            self.assertIn(marker, response.text)
        for filename in ("report.css", "report-data.js", "report-demo-core.js", "report.js", "report-demo.js", "pilot-data.js", "pilot.js"):
            self.assertEqual(self.client.get("/static/" + filename).status_code, 200)

    def test_old_workspace_remains_real_and_separate(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("新建分析", response.text)
        self.assertIn('href="/static/calibration.html"', response.text)
        self.assertIn("保存任务（不执行分析）", self.client.get("/static/calibration.html").text)
        self.assertIn('href="/report"', response.text)
        self.assertTrue(self.client.get("/capabilities").json()["analysis_available"])

    def test_report_has_no_external_runtime_assets(self):
        from html.parser import HTMLParser

        class Assets(HTMLParser):
            def __init__(self):
                super().__init__()
                self.assets = []

            def handle_starttag(self, tag, attrs):
                values = dict(attrs)
                if tag in {"script", "img"} and "src" in values:
                    self.assets.append(values["src"])
                if tag == "link" and values.get("rel") == "stylesheet":
                    self.assets.append(values["href"])

        parser = Assets()
        parser.feed(self.client.get("/report").text)
        self.assertEqual(len(parser.assets), 7)
        self.assertTrue(all("://" not in path for path in parser.assets))

    def test_v2_has_progress_and_complete_demo(self):
        html = self.client.get("/report").text
        for marker in ('id="progress"', 'id="demo-report"', 'id="print-report"', 'id="demo-reset"'):
            self.assertIn(marker, html)
        self.assertEqual(html.count("data-step="), 4)
        self.assertIn("报告模板", html)

    def test_print_is_scoped_to_report(self):
        css = self.client.get("/static/report.css").text
        self.assertIn("@media print", css)
        self.assertIn("body.printing-report #demo>*{display:none!important}", css)
        self.assertIn("body.printing-report #demo-report{display:block!important}", css)

    def test_html_ids_are_unique(self):
        from html.parser import HTMLParser

        class IDs(HTMLParser):
            def __init__(self):
                super().__init__()
                self.ids = []

            def handle_starttag(self, tag, attrs):
                values = dict(attrs)
                if "id" in values:
                    self.ids.append(values["id"])

        parser = IDs()
        parser.feed(self.client.get("/report").text)
        self.assertEqual(len(parser.ids), len(set(parser.ids)))

    def test_demo_controller_has_no_business_io(self):
        for filename in ("report-demo-core.js", "report-demo.js"):
            source = self.client.get("/static/" + filename).text
            for forbidden in ("fetch(", "XMLHttpRequest", "/analysis/", "/media/images", "localStorage"):
                self.assertNotIn(forbidden, source)


if __name__ == "__main__":
    unittest.main()

