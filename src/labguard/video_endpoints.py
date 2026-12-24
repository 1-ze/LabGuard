"""MP4 upload, metadata, and playback endpoints."""
from __future__ import annotations

import hashlib
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from .db import connect, create_media_asset
from .media import ImageStore, MediaValidationError, prepare_rgb_frame
from .video import VideoStore, open_video


def video_metadata(connection: sqlite3.Connection, media_id: str) -> dict | None:
    row = connection.execute(
        """SELECT m.*, v.calibration_media_id, v.duration_seconds FROM media_asset m
           JOIN video_asset v USING (media_id) WHERE media_id=?""",
        (media_id,),
    ).fetchone()
    if row is None:
        return None
    return {
        **dict(row),
        "preview_url": f"/media/images/{row['calibration_media_id']}/content",
        "content_url": f"/media/videos/{media_id}/content",
    }


def _persist_video(
    database: Path, image_store: ImageStore, video_store: VideoStore, temporary: Path,
    size: int, sha256: str,
) -> dict:
    with open_video(temporary) as reader:
        first = next(reader.samples(), None)
        if first is None:
            raise MediaValidationError("video_no_timestamped_frames")
        duration = reader.duration_seconds
        preview = prepare_rgb_frame(first.rgb)
    media_id = uuid4().hex
    video_path = video_store.path_for(media_id)
    preview_path = None
    moved = False
    try:
        preview_id, preview_path = image_store.save(preview)
        temporary.rename(video_path)
        moved = True
        with connect(database) as connection:
            create_media_asset(
                connection,
                media_id=preview_id,
                media_path=f"uploads/{preview_id}.png",
                media_type="image",
                mime_type="image/png",
                width=preview.width,
                height=preview.height,
                byte_size=len(preview.data),
                sha256=preview.sha256,
            )
            create_media_asset(
                connection,
                media_id=media_id,
                media_path=f"uploads/videos/{media_id}.mp4",
                media_type="video",
                mime_type="video/mp4",
                width=preview.width,
                height=preview.height,
                byte_size=size,
                sha256=sha256,
            )
            connection.execute(
                "INSERT INTO video_asset VALUES (?, ?, ?)", (media_id, preview_id, duration)
            )
            result = video_metadata(connection, media_id)
    except Exception:
        if moved:
            video_path.unlink(missing_ok=True)
        if preview_path is not None:
            preview_path.unlink(missing_ok=True)
        raise
    assert result is not None
    return result


def register_video_routes(
    app: FastAPI, database: Path, image_store: ImageStore,
    video_store: VideoStore, max_upload_bytes: int,
) -> None:
    @app.post("/media/videos", status_code=201)
    async def upload_video(request: Request) -> dict:
        content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
        if content_type != "video/mp4":
            raise HTTPException(415, "unsupported_media_type")
        length = request.headers.get("content-length")
        if length is not None:
            try:
                declared_size = int(length)
            except ValueError as error:
                raise HTTPException(400, "invalid_content_length") from error
            if declared_size < 0:
                raise HTTPException(400, "invalid_content_length")
            if declared_size > max_upload_bytes:
                raise HTTPException(413, "video_too_large")

        temporary = None
        try:
            video_store.directory.mkdir(parents=True, exist_ok=True)
            # The temporary name is never routable and is removed on failed uploads.
            with NamedTemporaryFile(dir=video_store.directory, suffix=".part", delete=False) as out:
                temporary = Path(out.name)
                size = 0
                digest = hashlib.sha256()
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > max_upload_bytes:
                        raise HTTPException(413, "video_too_large")
                    out.write(chunk)
                    digest.update(chunk)
            if size == 0:
                raise HTTPException(422, "empty_video")
            return await run_in_threadpool(
                _persist_video, database, image_store, video_store, temporary, size,
                digest.hexdigest(),
            )
        except MediaValidationError as error:
            raise HTTPException(error.status_code, error.code) from error
        except (OSError, sqlite3.Error) as error:
            raise HTTPException(503, "media_storage_unavailable") from error
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    @app.get("/media/videos/{media_id}")
    def get_video_metadata(media_id: str) -> dict:
        try:
            path = video_store.path_for(media_id)
        except MediaValidationError as error:
            raise HTTPException(error.status_code, error.code) from error
        with connect(database) as connection:
            media = video_metadata(connection, media_id)
        if media is None:
            raise HTTPException(404, "media_not_found")
        if not path.is_file():
            raise HTTPException(404, "media_file_missing")
        return media

    @app.get("/media/videos/{media_id}/content")
    def get_video_content(media_id: str) -> FileResponse:
        get_video_metadata(media_id)
        return FileResponse(
            video_store.path_for(media_id),
            media_type="video/mp4",
            headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"},
        )
