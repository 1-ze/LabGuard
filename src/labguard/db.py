"""SQLite schema and small repository helpers for scenes and ROIs."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from .roi import NormalizedROI

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS media_asset (
    media_id TEXT PRIMARY KEY,
    media_path TEXT NOT NULL,
    media_type TEXT NOT NULL CHECK(media_type IN ('image', 'video')),
    mime_type TEXT NOT NULL,
    width INTEGER NOT NULL CHECK(width > 0),
    height INTEGER NOT NULL CHECK(height > 0),
    byte_size INTEGER NOT NULL CHECK(byte_size > 0),
    sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scene (
    scene_id TEXT PRIMARY KEY,
    scene_name TEXT NOT NULL,
    camera_id TEXT,
    reference_width INTEGER NOT NULL CHECK(reference_width > 0),
    reference_height INTEGER NOT NULL CHECK(reference_height > 0),
    status TEXT NOT NULL CHECK(status IN ('active', 'inactive')),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS roi (
    roi_id TEXT PRIMARY KEY,
    scene_id TEXT NOT NULL REFERENCES scene(scene_id),
    roi_type TEXT NOT NULL CHECK(roi_type IN ('operation_area', 'safety_passage')),
    polygon_json TEXT NOT NULL,
    version INTEGER NOT NULL CHECK(version > 0),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    active INTEGER NOT NULL CHECK(active IN (0, 1)),
    UNIQUE(scene_id, roi_type, version)
);

CREATE TABLE IF NOT EXISTS analysis_task (
    task_id TEXT PRIMARY KEY,
    mode TEXT NOT NULL CHECK(mode IN ('fixed_scene', 'temporary_upload', 'no_roi')),
    scene_id TEXT REFERENCES scene(scene_id),
    media_type TEXT NOT NULL CHECK(media_type IN ('image', 'video')),
    media_path TEXT NOT NULL,
    temporary_rois_json TEXT,
    status TEXT NOT NULL CHECK(status IN ('pending', 'running', 'completed', 'failed')),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS video_asset (
    media_id TEXT PRIMARY KEY REFERENCES media_asset(media_id),
    calibration_media_id TEXT NOT NULL REFERENCES media_asset(media_id),
    duration_seconds REAL NOT NULL CHECK(duration_seconds > 0)
);
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def connect(database_path: str | Path) -> Iterator[sqlite3.Connection]:
    connection = sqlite3.connect(str(database_path))
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize_database(database_path: str | Path) -> None:
    with connect(database_path) as connection:
        connection.executescript(SCHEMA_SQL)
        existing = {row["name"] for row in connection.execute("PRAGMA table_info(analysis_task)")}
        for name, definition in {
            "media_id": "TEXT REFERENCES media_asset(media_id)",
            "requested_risks_json": "TEXT",
            "roi_snapshot_json": "TEXT",
            "scene_revision": "INTEGER",
            "scene_reference_media_id": "TEXT REFERENCES media_asset(media_id)",
            "source_note": "TEXT NOT NULL DEFAULT ''",
            "run_requested_at": "TEXT",
            "updated_at": "TEXT",
            "progress_completed": "INTEGER NOT NULL DEFAULT 0",
            "progress_total": "INTEGER",
            "error_code": "TEXT",
            "result_json": "TEXT",
        }.items():
            if name not in existing:
                connection.execute(f"ALTER TABLE analysis_task ADD COLUMN {name} {definition}")
        existing_scene = {row["name"] for row in connection.execute("PRAGMA table_info(scene)")}
        for name, definition in {
            "reference_media_id": "TEXT REFERENCES media_asset(media_id)",
            "calibration_revision": "INTEGER NOT NULL DEFAULT 0",
            "calibration_status": "TEXT NOT NULL DEFAULT 'legacy' CHECK(calibration_status IN ('legacy','valid','invalid'))",
            "calibration_note": "TEXT NOT NULL DEFAULT ''",
            "calibrated_by": "TEXT",
            "calibrated_at": "TEXT",
        }.items():
            if name not in existing_scene:
                connection.execute(f"ALTER TABLE scene ADD COLUMN {name} {definition}")


def create_scene(
    connection: sqlite3.Connection,
    *,
    scene_id: str,
    scene_name: str,
    reference_width: int,
    reference_height: int,
    camera_id: str | None = None,
) -> None:
    connection.execute(
        """
        INSERT INTO scene (
            scene_id, scene_name, camera_id, reference_width,
            reference_height, status, created_at
        ) VALUES (?, ?, ?, ?, ?, 'active', ?)
        """,
        (scene_id, scene_name, camera_id, reference_width, reference_height, utc_now()),
    )


def get_scene(connection: sqlite3.Connection, scene_id: str) -> sqlite3.Row | None:
    return connection.execute(
        "SELECT * FROM scene WHERE scene_id = ?",
        (scene_id,),
    ).fetchone()


def list_scenes(connection: sqlite3.Connection) -> list[sqlite3.Row]:
    return list(connection.execute("SELECT * FROM scene ORDER BY created_at, scene_id"))


def add_roi_version(
    connection: sqlite3.Connection,
    *,
    roi_id: str,
    scene_id: str,
    roi: NormalizedROI,
    created_by: str,
) -> int:
    current = connection.execute(
        "SELECT COALESCE(MAX(version), 0) FROM roi WHERE scene_id = ? AND roi_type = ?",
        (scene_id, roi.roi_type.value),
    ).fetchone()[0]
    version = int(current) + 1

    connection.execute(
        "UPDATE roi SET active = 0 WHERE scene_id = ? AND roi_type = ?",
        (scene_id, roi.roi_type.value),
    )
    connection.execute(
        """
        INSERT INTO roi (
            roi_id, scene_id, roi_type, polygon_json, version,
            created_by, created_at, active
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 1)
        """,
        (
            roi_id,
            scene_id,
            roi.roi_type.value,
            json.dumps(roi.polygon),
            version,
            created_by,
            utc_now(),
        ),
    )
    return version


def get_active_rois(connection: sqlite3.Connection, scene_id: str) -> list[sqlite3.Row]:
    return list(
        connection.execute(
            "SELECT * FROM roi WHERE scene_id = ? AND active = 1 ORDER BY roi_type",
            (scene_id,),
        )
    )


def create_analysis_task(
    connection: sqlite3.Connection,
    *,
    task_id: str,
    mode: str,
    media_type: str,
    media_path: str,
    scene_id: str | None = None,
    temporary_rois: list[dict[str, object]] | None = None,
    media_id: str | None = None,
    requested_risks: list[str] | None = None,
    roi_snapshot: list[dict[str, object]] | None = None,
    scene_revision: int | None = None,
    scene_reference_media_id: str | None = None,
    source_note: str = "",
) -> None:
    connection.execute(
        """
        INSERT INTO analysis_task (
            task_id, mode, scene_id, media_type, media_path,
            temporary_rois_json, status, created_at, media_id,
            requested_risks_json, roi_snapshot_json, scene_revision, scene_reference_media_id,
            source_note
        ) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            task_id,
            mode,
            scene_id,
            media_type,
            media_path,
            json.dumps(temporary_rois) if temporary_rois else None,
            utc_now(),
            media_id,
            json.dumps(requested_risks) if requested_risks is not None else None,
            json.dumps(roi_snapshot) if roi_snapshot is not None else None,
            scene_revision,
            scene_reference_media_id,
            source_note,
        ),
    )


def create_media_asset(connection: sqlite3.Connection, **values: object) -> None:
    connection.execute(
        """INSERT INTO media_asset
        (media_id, media_path, media_type, mime_type, width, height, byte_size, sha256, created_at)
        VALUES (:media_id, :media_path, :media_type, :mime_type, :width, :height, :byte_size,
                :sha256, :created_at)""",
        {**values, "created_at": utc_now()},
    )


def get_media_asset(connection: sqlite3.Connection, media_id: str) -> sqlite3.Row | None:
    return connection.execute(
        "SELECT * FROM media_asset WHERE media_id = ?", (media_id,)
    ).fetchone()


def get_analysis_task(connection: sqlite3.Connection, task_id: str) -> sqlite3.Row | None:
    return connection.execute(
        "SELECT * FROM analysis_task WHERE task_id = ?",
        (task_id,),
    ).fetchone()
