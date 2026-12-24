"""Revisioned human review and portable exports for completed local tasks."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from .ai_reviews import configuration, current_ai_review, initialize_ai_reviews, register_ai_review_routes
from .clue_report import review_references
from .db import connect, get_analysis_task, utc_now
from .media import ImageStore, MediaValidationError
from .task_report import render_task_html, render_task_pdf


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["confirmed", "excluded", "uncertain"]
    notes: str = Field(default="", max_length=1000)


class ReviewUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    reviewer: str = Field(min_length=1, max_length=100)
    notes: str = Field(default="", max_length=4000)
    source_note: str = Field(default="", max_length=1500)
    decisions: dict[str, Decision] = Field(default_factory=dict, max_length=1000)
    revision: int = Field(ge=0)


def initialize_task_records(connection) -> None:
    initialize_ai_reviews(connection)
    connection.execute(
        """CREATE TABLE IF NOT EXISTS task_review_revision (
           task_id TEXT NOT NULL REFERENCES analysis_task(task_id),
           revision INTEGER NOT NULL CHECK(revision > 0),
           record_json TEXT NOT NULL,
           PRIMARY KEY(task_id, revision)
        )"""
    )


def current_review(connection, task_id: str) -> dict:
    row = connection.execute(
        """SELECT record_json FROM task_review_revision
           WHERE task_id = ? ORDER BY revision DESC LIMIT 1""",
        (task_id,),
    ).fetchone()
    if row:
        return json.loads(row["record_json"])
    return {
        "task_id": task_id, "reviewer": "", "notes": "", "source_note": "",
        "decisions": {}, "revision": 0, "updated_at": None,
    }


def frame_image(store: ImageStore, frame: dict) -> bytes:
    try:
        raw = store.path_for(frame["media_id"]).read_bytes()
    except (OSError, MediaValidationError) as error:
        raise HTTPException(409, "report_frame_missing") from error
    if not frame.get("sha256") or hashlib.sha256(raw).hexdigest() != frame["sha256"]:
        raise HTTPException(409, "report_frame_integrity_mismatch")
    return raw


def register_task_record_routes(app: FastAPI, db_path: Path, store: ImageStore, get_task) -> None:
    register_ai_review_routes(app, db_path, get_task, current_review)

    @app.get("/analysis/tasks/{task_id}/review")
    def get_review(task_id: str, response: Response) -> dict:
        with connect(db_path) as connection:
            if get_analysis_task(connection, task_id) is None:
                raise HTTPException(404, "analysis task not found")
            result = current_review(connection, task_id)
        response.headers["Cache-Control"] = "no-store"
        return result

    @app.put("/analysis/tasks/{task_id}/review")
    def put_review(task_id: str, payload: ReviewUpdate, response: Response) -> dict:
        task = get_task(task_id)
        if task["status"] != "completed":
            raise HTTPException(409, "task_not_completed")
        if payload.decisions.keys() - {event["event_id"] for event in task["events"]}:
            raise HTTPException(422, "review_event_not_found")

        with connect(db_path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            current = current_review(connection, task_id)
            if payload.revision != current["revision"]:
                raise HTTPException(409, "review_revision_conflict")
            record = {
                **payload.model_dump(mode="json"), "task_id": task_id,
                "revision": payload.revision + 1, "updated_at": utc_now(),
                "references": current.get("references") or review_references(),
            }
            connection.execute(
                "INSERT INTO task_review_revision VALUES (?, ?, ?)",
                (task_id, record["revision"], json.dumps(record, ensure_ascii=False)),
            )
        response.headers["Cache-Control"] = "no-store"
        return record

    @app.get("/analysis/tasks/{task_id}/report.{format_name}")
    def task_report(
        task_id: str, format_name: Literal["html", "pdf", "json"], inline: bool = False
    ) -> Response:
        task = get_task(task_id)
        if task["status"] != "completed":
            raise HTTPException(409, "task_not_completed")
        with connect(db_path) as connection:
            review = current_review(connection, task_id)
            refs = review.get("references") or review_references()
            ai_review = current_ai_review(connection, task_id, refs)
        if ai_review["status"] == "not_requested" and configuration()[0] is None:
            ai_review["status"] = "not_configured"
        snapshot = {
            "kind": "labguard_task_report", "schema_version": 1,
            "task": task, "review": review, "references": refs,
            "ai_review": ai_review,
        }
        filename = quote(f"LabGuard-{task_id}.{format_name}", safe="")
        disposition = "inline" if inline and format_name == "html" else "attachment"
        headers = {
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{filename}",
            "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
        }
        if format_name == "json":
            return Response(json.dumps(snapshot, ensure_ascii=False, indent=2),
                            media_type="application/json", headers=headers)
        get_image = lambda frame: frame_image(store, frame)
        if format_name == "html":
            return Response(render_task_html(snapshot, get_image), media_type="text/html",
                            headers=headers)
        return Response(render_task_pdf(snapshot, get_image), media_type="application/pdf",
                        headers=headers)
