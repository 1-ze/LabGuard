"""Integration checks against a loopback chat-completions service with a fake key."""

import json
import os
import sys
import tempfile
import threading
import unittest
from collections import deque
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fastapi.testclient import TestClient  # noqa: E402

from labguard.api import create_app  # noqa: E402
from labguard.db import connect, create_analysis_task, initialize_database  # noqa: E402

VALID_ADVICE = {
    "summary": "<script>人工检查时序证据</script>",
    "evidence_ids": ["E001"],
    "reference_ids": ["B005"],
    "uncertainties": ["画面可能为蒸汽"],
    "suggested_checks": ["查看相邻时间点"],
}
FAKE_KEY = "labguard-test-key-not-a-credential"
TASK_ID = "local-test-private-id"
AI_ROUTE = f"/analysis/tasks/{TASK_ID}/ai-review"
REPORT_ROUTE = f"/analysis/tasks/{TASK_ID}/report.json"


@contextmanager
def mock_chat_service(*responses):
    """Yield the configured local endpoint and the ordered requests it receives."""
    inbox = deque(responses)
    captured = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            captured.append((self.path, dict(self.headers.items()), body))
            code, result = inbox.popleft() if inbox else (503, {"error": "unexpected request"})
            raw = json.dumps(result).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/chat/completions", captured
        finally:
            server.shutdown()
            worker.join()


def response_for(advice):
    """Wrap structured content exactly as the chat provider's endpoint returns it."""
    return chat_content(json.dumps(advice, ensure_ascii=False))


def chat_content(content, *, finish_reason="stop"):
    return 200, {"choices": [{"message": {"content": content}, "finish_reason": finish_reason}]}


class LocalAiIntegrationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.database = Path(temporary.name) / "ai-tests.sqlite3"
        initialize_database(self.database)
        with connect(self.database) as connection:
            for task_id in (TASK_ID, "pending-test"):
                create_analysis_task(
                    connection, task_id=task_id, mode="no_roi", media_type="image",
                    media_path="private-capture-name.png", requested_risks=["R2"], roi_snapshot=[],
                    source_note="PRIVATE_MEDIA_NOTE_DO_NOT_SEND",
                )
            event = {
                "event_id": "E001", "risk_id": "R2", "observation_state": "candidate",
                "relation": "visible_plume", "start_seconds": None, "end_seconds": None,
                "observation_count": 1, "reason": "Algorithm-owned cue",
                "evidence_ids": [], "raw_private": "PRIVATE_EVENT_DATA_DO_NOT_SEND",
            }
            connection.execute(
                "UPDATE analysis_task SET status='completed', result_json=? WHERE task_id=?",
                (json.dumps({"events": [event], "frames": []}), TASK_ID),
            )
        environment = patch.dict(os.environ, {"DEEPSEEK_API_KEY": "", "DEEPSEEK_MODEL": "deepseek-flash",
                                              "DEEPSEEK_API_URL": ""})
        environment.start()
        self.addCleanup(environment.stop)

    def assert_status(self, response, status):
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], status)
        return response.json()

    def test_not_configured_allows_local_human_review_and_report(self):
        with TestClient(create_app(self.database), base_url="http://127.0.0.1") as client:
            disabled = self.assert_status(client.get(AI_ROUTE), "not_configured")
            self.assertFalse(disabled["configured"])
            self.assert_status(client.post(AI_ROUTE, json={}), "not_configured")
            human = client.put(f"/analysis/tasks/{TASK_ID}/review", json={
                "reviewer": "本地复核", "revision": 0, "notes": "PRIVATE_HUMAN_REVIEW_DO_NOT_SEND",
                "decisions": {"E001": {"decision": "uncertain", "notes": "蒸汽对照"}},
            })
            self.assertEqual(human.status_code, 200, human.text)
            report = client.get(REPORT_ROUTE)
            self.assertEqual(report.status_code, 200, report.text)
            self.assertEqual(report.json()["ai_review"]["status"], "not_configured")
            self.assertEqual(report.json()["review"]["revision"], 1)

    def test_explicit_request_sends_minimal_context_and_persists_valid_advice(self):
        with mock_chat_service(response_for(VALID_ADVICE)) as (endpoint, captured):
            with patch.dict(os.environ, {"DEEPSEEK_API_URL": endpoint, "DEEPSEEK_API_KEY": FAKE_KEY}):
                with TestClient(create_app(self.database), base_url="http://127.0.0.1") as client:
                    waiting = self.assert_status(client.get(AI_ROUTE), "not_requested")
                    self.assertTrue(waiting["configured"])
                    reviewer = client.put(f"/analysis/tasks/{TASK_ID}/review", json={
                        "reviewer": "PRIVATE_HUMAN_REVIEW_DO_NOT_SEND", "revision": 0,
                        "notes": "PRIVATE_HUMAN_NOTE_DO_NOT_SEND",
                    })
                    self.assertEqual(reviewer.status_code, 200, reviewer.text)
                    self.assertEqual(client.get(REPORT_ROUTE).status_code, 200)
                    self.assertEqual(captured, [])

                    advice = self.assert_status(client.post(AI_ROUTE, json={}), "succeeded")
                    for field, value in VALID_ADVICE.items():
                        self.assertEqual(advice[field], value)
                    self.assertTrue(advice["updated_at"])
                    self.assertEqual(advice["model"], "deepseek-flash")
                    self.assertEqual(advice["submitted_evidence_ids"], ["E001"])
                    self.assertEqual(advice["omitted_event_count"], 0)
                    self.assertEqual([ref["id"] for ref in advice["reference_details"]], ["B005"])
                    self.assertTrue(advice["reference_details"][0]["locator"])
                    report = client.get(REPORT_ROUTE).json()
                    self.assertEqual(report["ai_review"]["summary"], VALID_ADVICE["summary"])
                    self.assertEqual(report["review"]["revision"], 1)
                    self.assertNotIn(FAKE_KEY, json.dumps(report))
                    html = client.get(f"/analysis/tasks/{TASK_ID}/report.html")
                    self.assertEqual(html.status_code, 200, html.text)
                    self.assertIn("&lt;script&gt;人工检查时序证据&lt;/script&gt;", html.text)
                    self.assertNotIn(VALID_ADVICE["summary"], html.text)

                with TestClient(create_app(self.database), base_url="http://127.0.0.1") as restored:
                    self.assertEqual(restored.get(AI_ROUTE).json(), advice)

            self.assertEqual(len(captured), 1)
            path, headers, body = captured[0]
            self.assertEqual(path, "/chat/completions")
            self.assertEqual(headers["Authorization"], f"Bearer {FAKE_KEY}")
            self.assertEqual(headers["Content-Type"], "application/json")
            self.assertEqual(body["model"], "deepseek-flash")
            self.assertIs(body["stream"], False)
            self.assertIn("user", [message["role"] for message in body["messages"]])
            serialized = json.dumps(body, ensure_ascii=False)
            for allowed in ("E001", "B005", "R2", "Algorithm-owned cue"):
                self.assertIn(allowed, serialized)
            for private in (TASK_ID, FAKE_KEY, "private-capture-name.png", "PRIVATE_MEDIA_NOTE_DO_NOT_SEND",
                            "PRIVATE_EVENT_DATA_DO_NOT_SEND", "PRIVATE_HUMAN_REVIEW_DO_NOT_SEND",
                            "PRIVATE_HUMAN_NOTE_DO_NOT_SEND"):
                self.assertNotIn(private, serialized)

    def test_accepts_fenced_json_without_attempting_a_correction(self):
        fenced = "```json\n" + json.dumps(VALID_ADVICE, ensure_ascii=False) + "\n```"
        with (
            mock_chat_service(chat_content(fenced)) as (endpoint, captured),
            patch.dict(os.environ, {"DEEPSEEK_API_URL": endpoint, "DEEPSEEK_API_KEY": FAKE_KEY}),
            TestClient(create_app(self.database), base_url="http://127.0.0.1") as client,
        ):
            advice = self.assert_status(client.post(AI_ROUTE, json={}), "succeeded")
            self.assertEqual(advice["summary"], VALID_ADVICE["summary"])
            self.assertFalse(advice["validation_retry"])
            self.assertIsNone(advice["validation_code"])
            self.assertEqual(len(captured), 1)

    def test_one_correction_recovers_from_prefix_prose_without_resending_it(self):
        raw_marker = "PRIVATE_INVALID_PROVIDER_TEXT"
        content = f"{raw_marker}\n```json\n{json.dumps(VALID_ADVICE)}\n```"
        with (
            mock_chat_service(chat_content(content), response_for(VALID_ADVICE)) as (endpoint, captured),
            patch.dict(os.environ, {"DEEPSEEK_API_URL": endpoint, "DEEPSEEK_API_KEY": FAKE_KEY}),
            TestClient(create_app(self.database), base_url="http://127.0.0.1") as client,
        ):
            advice = self.assert_status(client.post(AI_ROUTE, json={}), "succeeded")
            self.assertEqual(advice["summary"], VALID_ADVICE["summary"])
            self.assertTrue(advice["validation_retry"])
            self.assertEqual(advice["validation_code"], "invalid_json")
            self.assertIsNone(advice["error_code"])
            self.assertEqual(len(captured), 2)
            first, corrected = (request[2] for request in captured)
            self.assertNotEqual(first["messages"], corrected["messages"])
            retry_payload = json.dumps(corrected, ensure_ascii=False)
            self.assertIn("E001", retry_payload)
            self.assertIn("B005", retry_payload)
            self.assertNotIn(raw_marker, retry_payload)
            report = client.get(REPORT_ROUTE)
            self.assertEqual(report.status_code, 200, report.text)
            self.assertTrue(report.json()["ai_review"]["validation_retry"])
            self.assertNotIn(raw_marker, report.text)

    def test_diagnoses_provider_failures_without_exposing_raw_responses(self):
        from labguard.ai_provider import ProviderError, ProviderSettings, request_advice

        context = {"evidence": [{"id": "E001"}], "references": [{"id": "B005"}]}
        cases = [
            (chat_content("   "), "empty_content"),
            (chat_content('{"summary":"dangling', finish_reason="length"), "truncated_content"),
            (chat_content('{"summary": invalid_json_marker}'), "invalid_json"),
            (response_for({**VALID_ADVICE, "uncertainties": "expected an array"}), "invalid_schema"),
            (response_for({**VALID_ADVICE, "evidence_ids": ["E999"]}), "invalid_evidence_ids"),
            (response_for({**VALID_ADVICE, "reference_ids": ["B999"]}), "invalid_reference_ids"),
        ]
        with mock_chat_service(*(response for response, _ in cases)) as (endpoint, captured):
            for _, diagnostic in cases:
                with self.subTest(diagnostic=diagnostic):
                    with self.assertRaises(ProviderError) as caught:
                        request_advice(ProviderSettings(endpoint, FAKE_KEY), context)
                    self.assertEqual(str(caught.exception), "invalid_ai_response")
                    self.assertEqual(caught.exception.validation_code, diagnostic)
                    self.assertNotIn(FAKE_KEY, str(caught.exception))
                    self.assertNotIn("invalid_json_marker", str(caught.exception))
            self.assertEqual(len(captured), len(cases))

    def test_failed_correction_and_timeout_keep_last_good_advice(self):
        from labguard.ai_provider import ProviderError

        invalid_evidence = {**VALID_ADVICE, "summary": "INVALID_PROVIDER_SUMMARY",
                            "evidence_ids": ["E999"]}
        invalid_reference = {**VALID_ADVICE, "summary": "INVALID_CORRECTION_SUMMARY",
                             "reference_ids": ["B999"]}
        with mock_chat_service(
            response_for(VALID_ADVICE), response_for(invalid_evidence), response_for(invalid_reference),
        ) as (endpoint, captured):
            with patch.dict(os.environ, {"DEEPSEEK_API_URL": endpoint, "DEEPSEEK_API_KEY": FAKE_KEY}):
                with TestClient(create_app(self.database), base_url="http://127.0.0.1") as client:
                    succeeded = self.assert_status(client.post(AI_ROUTE, json={}), "succeeded")
                    invalid = self.assert_status(client.post(AI_ROUTE, json={}), "failed")
                    self.assertEqual(invalid["error_code"], "invalid_ai_response")
                    self.assertEqual(invalid["validation_code"], "invalid_reference_ids")
                    self.assertTrue(invalid["validation_retry"])
                    self.assertEqual(invalid["summary"], succeeded["summary"])
                    self.assertEqual(len(captured), 3)
                    self.assertNotIn("INVALID_PROVIDER_SUMMARY", json.dumps(captured[-1][2]))
                    with connect(self.database) as connection:
                        stored = connection.execute(
                            "SELECT advice_json, context_json FROM task_ai_review_attempt "
                            "WHERE task_id=? ORDER BY id",
                            (TASK_ID,),
                        ).fetchall()
                    self.assertEqual(len(stored), 2)
                    self.assertIsNone(stored[1]["advice_json"])
                    self.assertEqual(json.loads(stored[0]["advice_json"]), VALID_ADVICE)
                    self.assertNotIn("INVALID_", json.dumps([dict(row) for row in stored]))
                    with patch("labguard.ai_provider.request_advice",
                               side_effect=ProviderError("upstream_timeout")):
                        timeout = self.assert_status(client.post(AI_ROUTE, json={}), "failed")
                    self.assertEqual(timeout["error_code"], "upstream_timeout")
                    self.assertFalse(timeout["validation_retry"])
                    self.assertIsNone(timeout["validation_code"])
                    self.assertEqual(timeout["evidence_ids"], succeeded["evidence_ids"])
                    self.assertEqual(timeout["reference_ids"], succeeded["reference_ids"])
                    self.assertEqual(timeout["summary"], succeeded["summary"])
                    self.assertEqual(timeout["advice_model"], succeeded["model"])
                    self.assertEqual(timeout["reference_details"], succeeded["reference_details"])
                    report = client.get(REPORT_ROUTE).json()["ai_review"]
                    self.assertEqual(report["summary"], VALID_ADVICE["summary"])
                    self.assertEqual(report["error_code"], "upstream_timeout")
                    self.assertNotIn("INVALID_CORRECTION_SUMMARY", json.dumps(report))

                with TestClient(create_app(self.database), base_url="http://127.0.0.1") as restored:
                    self.assertEqual(restored.get(AI_ROUTE).json(), timeout)
            self.assertEqual(len(captured), 3)

    def test_pending_missing_and_invalid_requests_do_not_call_provider(self):
        with mock_chat_service() as (endpoint, captured):
            with patch.dict(os.environ, {"DEEPSEEK_API_URL": endpoint, "DEEPSEEK_API_KEY": FAKE_KEY}):
                with TestClient(create_app(self.database), base_url="http://127.0.0.1") as client:
                    pending = client.post("/analysis/tasks/pending-test/ai-review", json={})
                    self.assertEqual(pending.status_code, 409)
                    self.assertEqual(pending.json()["detail"], "task_not_completed")
                    self.assertEqual(client.get("/analysis/tasks/missing/ai-review").status_code, 404)
                    self.assertEqual(client.post("/analysis/tasks/missing/ai-review", json={}).status_code, 404)
                    payload = client.post(AI_ROUTE, json={"prompt": "PRIVATE_CLIENT_OVERRIDE"})
                    self.assertEqual(payload.status_code, 422, payload.text)
                    self.assertEqual(captured, [])
