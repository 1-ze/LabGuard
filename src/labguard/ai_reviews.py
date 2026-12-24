"""Persist optional AI advice without changing the local task or human review."""

from __future__ import annotations

import json
from threading import Lock

from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict

from . import ai_provider
from .ai_evidence import build_ai_context
from .clue_report import review_references
from .db import connect, utc_now


class AIReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


def initialize_ai_reviews(connection) -> None:
    connection.execute(
        """CREATE TABLE IF NOT EXISTS task_ai_review_attempt (
           id INTEGER PRIMARY KEY,
           task_id TEXT NOT NULL REFERENCES analysis_task(task_id),
           model TEXT NOT NULL,
           finished_at TEXT NOT NULL,
           error_code TEXT,
           advice_json TEXT,
           context_json TEXT,
           validation_code TEXT,
           validation_retry INTEGER NOT NULL DEFAULT 0
        )"""
    )
    columns = {column["name"] for column in connection.execute("PRAGMA table_info(task_ai_review_attempt)")}
    for name, definition in (
        ("context_json", "TEXT"), ("validation_code", "TEXT"),
        ("validation_retry", "INTEGER NOT NULL DEFAULT 0"),
    ):
        if name not in columns:
            connection.execute(f"ALTER TABLE task_ai_review_attempt ADD COLUMN {name} {definition}")
    connection.execute(
        "CREATE INDEX IF NOT EXISTS task_ai_review_order ON task_ai_review_attempt(task_id, id DESC)"
    )


def cited_references(references, cited_ids: list[str]) -> list[dict]:
    catalog = {item["id"]: item for item in references}
    fields = ("id", "document_title", "locator", "excerpt", "condition", "source_url")
    return [{field: catalog[ref_id][field] for field in fields}
            for ref_id in cited_ids if ref_id in catalog]


def current_ai_review(connection, task_id: str, task_references: dict | None = None) -> dict:
    base = {
        "status": "not_requested", "model": None, "error_code": None, "updated_at": None,
        "summary": None, "evidence_ids": [], "reference_ids": [], "uncertainties": [],
        "suggested_checks": [], "advice_model": None, "advice_updated_at": None,
        "reference_details": [], "submitted_evidence_ids": None, "omitted_event_count": None,
        "validation_code": None, "validation_retry": False,
    }
    latest = connection.execute(
        "SELECT * FROM task_ai_review_attempt WHERE task_id=? ORDER BY id DESC LIMIT 1",
        (task_id,),
    ).fetchone()
    if latest is None:
        return base
    base.update(
        status="failed" if latest["error_code"] else "succeeded",
        model=latest["model"], error_code=latest["error_code"], updated_at=latest["finished_at"],
        validation_code=latest["validation_code"], validation_retry=bool(latest["validation_retry"]),
    )
    saved = latest if latest["advice_json"] else connection.execute(
        """SELECT * FROM task_ai_review_attempt WHERE task_id=? AND advice_json IS NOT NULL
           ORDER BY id DESC LIMIT 1""",
        (task_id,),
    ).fetchone()
    if saved:
        base.update(json.loads(saved["advice_json"]),
                    advice_model=saved["model"], advice_updated_at=saved["finished_at"])
        if saved["context_json"]:
            context = json.loads(saved["context_json"])
            base["submitted_evidence_ids"] = context["submitted_evidence_ids"]
            base["omitted_event_count"] = context["omitted_event_count"]
            references = context["references"]
        else:
            references = (task_references or review_references())["results"]
        base["reference_details"] = cited_references(references, base["reference_ids"])
    return base


def configuration():
    try:
        return ai_provider.ProviderSettings.from_env(), None
    except ai_provider.ProviderError as error:
        return None, str(error)


def register_ai_review_routes(app: FastAPI, db_path, get_task, current_review) -> None:
    active: set[str] = set()
    lock = Lock()

    def view(record: dict, configured: bool, config_error: str | None) -> dict:
        if not configured and (record["status"] == "not_requested" or config_error):
            record["status"] = "not_configured"
            record["error_code"] = config_error
        return {**record, "configured": configured}

    @app.get("/analysis/tasks/{task_id}/ai-review")
    def read_ai_review(task_id: str, response: Response) -> dict:
        get_task(task_id)
        settings, error = configuration()
        with connect(db_path) as connection:
            refs = current_review(connection, task_id).get("references")
            record = current_ai_review(connection, task_id, refs)
        response.headers["Cache-Control"] = "no-store"
        return view(record, settings is not None, error)

    @app.post("/analysis/tasks/{task_id}/ai-review")
    def run_ai_review(task_id: str, payload: AIReviewRequest, request: Request, response: Response) -> dict:
        content_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
        if content_type != "application/json":
            raise HTTPException(415, "ai_review_requires_json")
        if request.url.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise HTTPException(403, "ai_review_invalid_origin")
        origin = request.headers.get("origin")
        if origin is not None and origin != f"{request.url.scheme}://{request.url.netloc}":
            raise HTTPException(403, "ai_review_invalid_origin")
        task = get_task(task_id)
        if task["status"] != "completed":
            raise HTTPException(409, "task_not_completed")
        response.headers["Cache-Control"] = "no-store"
        settings, config_error = configuration()
        with connect(db_path) as connection:
            references = current_review(connection, task_id).get("references") or review_references()
            if settings is None:
                return view(current_ai_review(connection, task_id, references), False, config_error)
        context = build_ai_context(task, references)
        snapshot = {
            "submitted_evidence_ids": [item["id"] for item in context["evidence"]],
            "omitted_event_count": context["omitted_event_count"],
            "references": cited_references(references["results"],
                                           [item["id"] for item in context["references"]]),
        }

        with lock:
            if task_id in active:
                raise HTTPException(409, "ai_review_in_progress")
            active.add(task_id)
        try:
            error_code, advice_json, validation_code = None, None, None
            validation_retry = False
            try:
                advice_json = ai_provider.request_advice(settings, context).model_dump_json()
            except ai_provider.ProviderError as error:
                error_code = str(error)
                validation_code = error.validation_code
                if validation_code in ai_provider.CORRECTIONS:
                    validation_retry = True
                    try:
                        advice_json = ai_provider.request_advice(
                            settings, context, correction=validation_code,
                        ).model_dump_json()
                        error_code = None
                    except ai_provider.ProviderError as retry_error:
                        error_code = str(retry_error)
                        validation_code = retry_error.validation_code or validation_code
            with connect(db_path) as connection:
                connection.execute(
                    """INSERT INTO task_ai_review_attempt
                       (task_id, model, finished_at, error_code, advice_json, context_json,
                        validation_code, validation_retry)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (task_id, settings.model, utc_now(), error_code, advice_json,
                     json.dumps(snapshot, ensure_ascii=False), validation_code, int(validation_retry)),
                )
                return view(current_ai_review(connection, task_id, references), True, None)
        finally:
            with lock:
                active.remove(task_id)
