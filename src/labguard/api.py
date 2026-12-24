"""Local FastAPI workspace for media, scene calibration and analysis tasks."""

from __future__ import annotations

import json
import os
import re
import sqlite3
from contextlib import asynccontextmanager
from math import isclose
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Query, Request, Response, status
from fastapi.responses import FileResponse, RedirectResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from . import __version__

from .db import (
    add_roi_version,
    connect,
    create_analysis_task,
    create_media_asset,
    create_scene,
    get_active_rois,
    get_analysis_task,
    get_media_asset,
    get_scene,
    initialize_database,
    list_scenes,
    utc_now,
)
from .media import (
    MAX_IMAGE_PIXELS,
    MAX_IMAGE_SIDE,
    MAX_UPLOAD_BYTES,
    ImageStore,
    MediaValidationError,
    prepare_image,
)
from .roi import NormalizedROI, ROIType, missing_required_rois
from .knowledge import load_pilot, pilot_image_path, search_references
from .clue_review import ReviewRequest, save_review, load_review
from .clue_report import review_references, verified_frame_context, render_report
from .object_inference import (
    ObjectInferenceError, ObjectInferenceService, ObjectRecord, ObjectRequest, verified_media_bytes,
)
from .task_records import initialize_task_records, register_task_record_routes
from .task_runner import TaskRunner, get_task_media
from .video import MAX_VIDEO_DURATION_SECONDS, MAX_VIDEO_UPLOAD_BYTES, VideoStore
from .video_endpoints import register_video_routes
from .schemas import (
    AnalysisMode,
    AnalysisRequest,
    AnalysisResponse,
    SceneCalibrationCreate,
    SceneCalibrationInvalidation,
    SceneCalibrationUpdate,
    SceneCreate,
    SceneROIAdd,
    TaskStatus,
)


def _default_database_path() -> Path:
    configured = os.environ.get("LABGUARD_DB_PATH")
    return Path(configured) if configured else Path("data") / "labguard.sqlite3"


def _scene_to_dict(row: sqlite3.Row) -> dict[str, object]:
    return dict(row)


def _roi_to_dict(row: sqlite3.Row) -> dict[str, object]:
    result = dict(row)
    result["polygon"] = json.loads(result.pop("polygon_json"))
    result["active"] = bool(result["active"])
    return result


def create_app(
    database_path: str | Path | None = None,
    *,
    upload_directory: str | Path | None = None,
    max_upload_bytes: int = MAX_UPLOAD_BYTES,
    max_image_pixels: int = MAX_IMAGE_PIXELS,
    max_video_upload_bytes: int = MAX_VIDEO_UPLOAD_BYTES,
    object_result_directory: str | Path | None = None,
) -> FastAPI:
    resolved_database = Path(database_path) if database_path else _default_database_path()
    store = ImageStore(
        Path(upload_directory) if upload_directory else resolved_database.parent / "uploads"
    )
    video_store = VideoStore(store.directory / "videos")
    task_runner = TaskRunner(resolved_database, store, video_store)
    static_directory = Path(__file__).parent / "static"
    object_service = ObjectInferenceService(
        Path(object_result_directory) if object_result_directory else
        resolved_database.parent / (resolved_database.stem + "-object-results")
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        resolved_database.parent.mkdir(parents=True, exist_ok=True)
        initialize_database(resolved_database)
        with connect(resolved_database) as connection:
            initialize_task_records(connection)
        task_runner.start()
        try:
            yield
        finally:
            await run_in_threadpool(task_runner.close)

    app = FastAPI(
        title="LabGuard API",
        version=__version__,
        description="Local image and MP4 analysis, evidence inspection and human review.",
        lifespan=lifespan,
    )
    app.state.database_path = resolved_database
    app.state.image_store = store
    app.state.object_detection_service = object_service
    review_directory = resolved_database.parent / (resolved_database.stem + "-clue-reviews")
    app.mount("/static", StaticFiles(directory=static_directory), name="static")
    register_video_routes(app, resolved_database, store, video_store, max_video_upload_bytes)

    @app.get("/", include_in_schema=False)
    def workspace_page() -> FileResponse:
        return FileResponse(static_directory / "index.html", media_type="text/html")

    @app.get("/report", include_in_schema=False)
    def report_page() -> RedirectResponse:
        return RedirectResponse("/static/report.html")

    @app.get("/capabilities")
    def capabilities() -> dict[str, object]:
        return {
            "image_upload": True,
            "video_upload": True,
            "analysis_available": True,
            "max_upload_bytes": max_upload_bytes,
            "max_video_upload_bytes": max_video_upload_bytes,
            "max_video_duration_seconds": MAX_VIDEO_DURATION_SECONDS,
            "max_image_pixels": max_image_pixels,
            "max_image_side": MAX_IMAGE_SIDE,
            "supported_mime_types": ["image/jpeg", "image/png", "video/mp4"],
        }

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/resources/pilot")
    def reference_pilot() -> dict:
        try:
            return load_pilot()
        except (OSError, ValueError) as error:
            raise HTTPException(503, "reference_corpus_unavailable") from error

    @app.get("/resources/pilot/images/{image_id}")
    def reference_image(image_id: str) -> FileResponse:
        try:
            path = pilot_image_path(image_id)
        except (OSError, ValueError) as error:
            raise HTTPException(503, "reference_corpus_unavailable") from error
        if path is None:
            raise HTTPException(404, "pilot_image_not_found")
        return FileResponse(path, media_type="image/png", headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})

    @app.get("/knowledge/search")
    def knowledge_search(
        q: str = Query(min_length=1, max_length=200),
        scope: Literal["chemistry", "biology", "all"] = "chemistry",
        limit: int = Query(default=3, ge=1, le=5),
    ) -> dict:
        if not q.strip():
            raise HTTPException(422, "empty_query")
        try:
            return search_references(q, scope, limit)
        except (OSError, ValueError) as error:
            raise HTTPException(503, "reference_corpus_unavailable") from error

    @app.post("/media/images", status_code=201)
    async def upload_image(request: Request) -> dict[str, object]:
        content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
        if content_type not in {"image/jpeg", "image/png"}:
            raise HTTPException(status_code=415, detail="unsupported_media_type")
        length = request.headers.get("content-length")
        if length is not None:
            try:
                declared_size = int(length)
            except ValueError as error:
                raise HTTPException(status_code=400, detail="invalid_content_length") from error
            if declared_size < 0:
                raise HTTPException(status_code=400, detail="invalid_content_length")
            if declared_size > max_upload_bytes:
                raise HTTPException(status_code=413, detail="image_too_large")
        payload = bytearray()
        async for chunk in request.stream():
            if len(payload) + len(chunk) > max_upload_bytes:
                raise HTTPException(status_code=413, detail="image_too_large")
            payload.extend(chunk)
        try:
            image = await run_in_threadpool(
                prepare_image,
                bytes(payload),
                content_type,
                max_bytes=max_upload_bytes,
                max_pixels=max_image_pixels,
            )
        except MediaValidationError as error:
            raise HTTPException(status_code=error.status_code, detail=error.code) from error
        try:
            media_id, saved_path = await run_in_threadpool(store.save, image)
        except OSError as error:
            raise HTTPException(status_code=503, detail="media_storage_unavailable") from error
        try:
            with connect(resolved_database) as connection:
                create_media_asset(
                    connection,
                    media_id=media_id,
                    media_path=f"uploads/{media_id}.png",
                    media_type="image",
                    mime_type="image/png",
                    width=image.width,
                    height=image.height,
                    byte_size=len(image.data),
                    sha256=image.sha256,
                )
                row = get_media_asset(connection, media_id)
        except Exception as error:
            saved_path.unlink(missing_ok=True)
            raise HTTPException(status_code=500, detail="media_storage_error") from error
        assert row is not None
        return {**dict(row), "preview_url": f"/media/images/{media_id}/content"}

    @app.get("/media/images/{media_id}")
    def media_metadata(media_id: str) -> dict[str, object]:
        try:
            store.path_for(media_id)
        except MediaValidationError as error:
            raise HTTPException(status_code=404, detail=error.code) from error
        with connect(resolved_database) as connection:
            row = get_media_asset(connection, media_id)
        if row is None or row["media_type"] != "image":
            raise HTTPException(status_code=404, detail="media_not_found")
        return {**dict(row), "preview_url": f"/media/images/{media_id}/content"}

    @app.get("/media/images/{media_id}/content")
    def image_content(media_id: str) -> FileResponse:
        media_metadata(media_id)
        path = store.path_for(media_id)
        if not path.is_file():
            raise HTTPException(status_code=404, detail="media_file_missing")
        return FileResponse(
            path,
            media_type="image/png",
            headers={
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "no-store",
            },
        )

    def object_error(error: ObjectInferenceError) -> HTTPException:
        headers = {"Retry-After": "3"} if error.status_code == 429 else None
        return HTTPException(error.status_code, error.code, headers=headers)

    @app.get("/objects/capabilities")
    def object_capabilities() -> dict:
        return {"configured": object_service.worker.configured,
                "runtime_probe": "not_checked", "labels": ["person", "phone"],
                "scope": "local_image_object_detection_only", "risk_analysis_available": False,
                "video_upload": False, "max_concurrent_runs_per_process": 1,
                "timeout_seconds": 45, "score_threshold": 0.25}

    @app.post("/objects/detect", response_model=ObjectRecord, status_code=201)
    async def detect_objects(payload: ObjectRequest, response: Response) -> ObjectRecord:
        media = media_metadata(payload.media_id)
        try:
            result = await run_in_threadpool(
                object_service.detect, media, store.path_for(payload.media_id)
            )
        except ObjectInferenceError as error:
            raise object_error(error) from error
        response.headers["Cache-Control"] = "no-store"
        return result

    @app.get("/objects/results/{detection_id}", response_model=ObjectRecord)
    async def object_result(detection_id: str, response: Response) -> ObjectRecord:
        try:
            result = await run_in_threadpool(object_service.store.get, detection_id)
            media = media_metadata(result.media_id)
            if result.input_sha256 != media["sha256"] or (result.width, result.height) != (media["width"], media["height"]):
                raise ObjectInferenceError("object_record_image_mismatch", 409)
            await run_in_threadpool(verified_media_bytes, media, store.path_for(result.media_id))
        except ObjectInferenceError as error:
            raise object_error(error) from error
        response.headers["Cache-Control"] = "no-store"
        return result

    @app.post("/clues/reviews", status_code=201)
    async def create_clue_review(payload: ReviewRequest, response: Response) -> dict:
        detection = await object_result(payload.detection_id, response)
        try:
            context = await run_in_threadpool(
                verified_frame_context, payload.source_frame_id, detection.input_sha256
            ) if payload.source_frame_id else None
            return await run_in_threadpool(
                save_review, review_directory, payload, detection.model_dump(mode="json"),
                review_references(), context,
            )
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        except OSError as error:
            raise HTTPException(503, "clue_storage_unavailable") from error

    @app.get("/clues/references")
    def clue_references() -> dict:
        return review_references()

    @app.get("/clues/reviews/{review_id}")
    async def get_clue_review(review_id: str, response: Response) -> dict:
        try:
            record = await run_in_threadpool(load_review, review_directory, review_id)
        except FileNotFoundError as error:
            raise HTTPException(404, "clue_review_not_found") from error
        except (OSError, ValueError) as error:
            raise HTTPException(503, "clue_record_unavailable") from error
        await object_result(record["detection_id"], response)
        return record

    @app.get("/clues/reviews/{review_id}/report", response_class=HTMLResponse)
    async def clue_report(review_id: str, response: Response, download: bool = False):
        record = await get_clue_review(review_id, response)
        try:
            media = media_metadata(record["detection"]["media_id"])
            raw = await run_in_threadpool(verified_media_bytes, media, store.path_for(media["media_id"]))
            html = await run_in_threadpool(render_report, record, raw)
        except ObjectInferenceError as error:
            raise object_error(error) from error
        except (ValueError, KeyError, TypeError) as error:
            raise HTTPException(409, "clue_report_snapshot_invalid") from error
        return HTMLResponse(html, headers={
            "Content-Disposition": f'{"attachment" if download else "inline"}; filename="LabGuard-{review_id}.html"',
            "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
        })

    @app.post("/scenes", status_code=status.HTTP_201_CREATED)
    def create_scene_endpoint(payload: SceneCreate) -> dict[str, object]:
        try:
            with connect(resolved_database) as connection:
                create_scene(connection, **payload.model_dump())
                row = get_scene(connection, payload.scene_id)
        except sqlite3.IntegrityError as error:
            raise HTTPException(status_code=409, detail="scene_id already exists") from error
        assert row is not None
        return _scene_to_dict(row)

    @app.get("/scenes")
    def list_scenes_endpoint() -> list[dict[str, object]]:
        with connect(resolved_database) as connection:
            return [_scene_to_dict(row) for row in list_scenes(connection)]

    def checked_reference(connection: sqlite3.Connection, media_id: str) -> sqlite3.Row:
        media = get_media_asset(connection, media_id)
        if media is None or media["media_type"] != "image":
            raise HTTPException(status_code=404, detail="media_not_found")
        if not store.path_for(media_id).is_file():
            raise HTTPException(status_code=404, detail="media_file_missing")
        return media

    def require_revision(scene: sqlite3.Row | None, expected: int) -> sqlite3.Row:
        if scene is None or scene["status"] != "active":
            raise HTTPException(status_code=404, detail="active scene not found")
        if scene["calibration_revision"] != expected:
            raise HTTPException(status_code=409, detail="scene_revision_conflict")
        return scene

    def persist_calibration(
        connection: sqlite3.Connection,
        scene_id: str,
        payload: SceneCalibrationCreate | SceneCalibrationUpdate,
        media: sqlite3.Row,
    ) -> dict[str, object]:
        # Caller holds BEGIN IMMEDIATE: both ROI versions and the reference commit together.
        for roi in payload.rois:
            add_roi_version(
                connection,
                roi_id=uuid4().hex,
                scene_id=scene_id,
                roi=NormalizedROI.build(roi.roi_type, roi.polygon),
                created_by=payload.created_by,
            )
        connection.execute(
            """UPDATE scene SET reference_media_id=?, reference_width=?, reference_height=?,
               calibration_revision=calibration_revision+1, calibration_status='valid',
               calibration_note='', calibrated_by=?, calibrated_at=? WHERE scene_id=?""",
            (
                payload.media_id,
                media["width"],
                media["height"],
                payload.created_by,
                utc_now(),
                scene_id,
            ),
        )
        return {
            **dict(get_scene(connection, scene_id)),
            "rois": [_roi_to_dict(row) for row in get_active_rois(connection, scene_id)],
        }

    @app.post("/scenes/calibrations", status_code=201)
    def create_calibrated_scene(payload: SceneCalibrationCreate) -> dict[str, object]:
        with connect(resolved_database) as connection:
            connection.execute("BEGIN IMMEDIATE")
            media = checked_reference(connection, payload.media_id)
            scene_id = "scene-" + uuid4().hex
            create_scene(
                connection,
                scene_id=scene_id,
                scene_name=payload.scene_name,
                camera_id=payload.camera_id,
                reference_width=media["width"],
                reference_height=media["height"],
            )
            return persist_calibration(connection, scene_id, payload, media)

    @app.put("/scenes/{scene_id}/calibration")
    def update_calibrated_scene(
        scene_id: str, payload: SceneCalibrationUpdate
    ) -> dict[str, object]:
        with connect(resolved_database) as connection:
            connection.execute("BEGIN IMMEDIATE")
            require_revision(get_scene(connection, scene_id), payload.expected_revision)
            media = checked_reference(connection, payload.media_id)
            return persist_calibration(connection, scene_id, payload, media)

    @app.post("/scenes/{scene_id}/invalidate")
    def invalidate_calibration(
        scene_id: str, payload: SceneCalibrationInvalidation
    ) -> dict[str, object]:
        with connect(resolved_database) as connection:
            connection.execute("BEGIN IMMEDIATE")
            require_revision(get_scene(connection, scene_id), payload.expected_revision)
            connection.execute(
                """UPDATE scene SET calibration_status='invalid', calibration_note=?,
                   calibration_revision=calibration_revision+1 WHERE scene_id=?""",
                (payload.reason, scene_id),
            )
            return dict(get_scene(connection, scene_id))

    @app.get("/scenes/{scene_id}")
    def get_scene_endpoint(scene_id: str) -> dict[str, object]:
        with connect(resolved_database) as connection:
            row = get_scene(connection, scene_id)
        if row is None:
            raise HTTPException(status_code=404, detail="scene not found")
        return _scene_to_dict(row)

    @app.get("/scenes/{scene_id}/calibration")
    def get_calibration(scene_id: str) -> dict[str, object]:
        with connect(resolved_database) as connection:
            connection.execute("BEGIN")
            scene = get_scene(connection, scene_id)
            if scene is None:
                raise HTTPException(status_code=404, detail="scene not found")
            return {
                **dict(scene),
                "rois": [_roi_to_dict(row) for row in get_active_rois(connection, scene_id)],
            }

    @app.post("/scenes/{scene_id}/rois", status_code=status.HTTP_201_CREATED)
    def add_scene_roi_endpoint(scene_id: str, payload: SceneROIAdd) -> dict[str, object]:
        roi = NormalizedROI.build(payload.roi.roi_type, payload.roi.polygon)
        try:
            with connect(resolved_database) as connection:
                connection.execute("BEGIN IMMEDIATE")
                if get_scene(connection, scene_id) is None:
                    raise HTTPException(status_code=404, detail="scene not found")
                version = add_roi_version(
                    connection,
                    roi_id=payload.roi_id,
                    scene_id=scene_id,
                    roi=roi,
                    created_by=payload.created_by,
                )
                connection.execute(
                    """UPDATE scene SET calibration_revision=calibration_revision+1,
                       calibration_status=CASE WHEN reference_media_id IS NULL THEN 'legacy' ELSE 'invalid' END,
                       calibration_note='single_roi_updated' WHERE scene_id=?""",
                    (scene_id,),
                )
                row = connection.execute(
                    "SELECT * FROM roi WHERE roi_id = ?",
                    (payload.roi_id,),
                ).fetchone()
        except sqlite3.IntegrityError as error:
            raise HTTPException(status_code=409, detail="roi_id already exists") from error
        assert row is not None
        result = _roi_to_dict(row)
        result["version"] = version
        return result

    @app.get("/scenes/{scene_id}/rois")
    def get_scene_rois_endpoint(scene_id: str) -> list[dict[str, object]]:
        with connect(resolved_database) as connection:
            if get_scene(connection, scene_id) is None:
                raise HTTPException(status_code=404, detail="scene not found")
            rows = get_active_rois(connection, scene_id)
        return [_roi_to_dict(row) for row in rows]

    def persist_analysis_task(
        payload: AnalysisRequest, *, enqueue: bool = False
    ) -> AnalysisResponse:
        stored_types: set[ROIType] = set()
        roi_versions: dict[str, str | int] = {}
        roi_snapshot: list[dict[str, object]] = []
        scene_revision: int | None = None
        reference_media_id: str | None = None

        with connect(resolved_database) as connection:
            connection.execute("BEGIN IMMEDIATE")
            media_path = payload.media_path
            media = None
            if payload.media_id:
                media = get_media_asset(connection, payload.media_id)
                if media is None:
                    raise HTTPException(status_code=404, detail="media_not_found")
                if media["media_type"] != payload.media_type.value:
                    raise HTTPException(status_code=422, detail="media_type_mismatch")
                asset_store = video_store if payload.media_type.value == "video" else store
                if not asset_store.path_for(payload.media_id).is_file():
                    raise HTTPException(status_code=404, detail="media_file_missing")
                media_path = media["media_path"]
            if payload.mode is AnalysisMode.FIXED_SCENE:
                scene = get_scene(connection, payload.scene_id or "")
                if scene is None or scene["status"] != "active":
                    raise HTTPException(status_code=404, detail="active scene not found")
                if media is not None and not isclose(
                    media["width"] / media["height"],
                    scene["reference_width"] / scene["reference_height"],
                    rel_tol=0.001,
                ):
                    raise HTTPException(status_code=422, detail="scene_aspect_ratio_mismatch")
                if scene["calibration_status"] == "invalid":
                    raise HTTPException(status_code=422, detail="scene_calibration_invalid")
                if media is not None:
                    if scene["calibration_status"] != "valid" or not scene["reference_media_id"]:
                        raise HTTPException(status_code=422, detail="scene_calibration_required")
                    if payload.scene_revision != scene["calibration_revision"]:
                        raise HTTPException(status_code=409, detail="scene_revision_conflict")
                    if not payload.scene_view_confirmed:
                        raise HTTPException(
                            status_code=422, detail="scene_view_confirmation_required"
                        )
                    checked_reference(connection, scene["reference_media_id"])
                    scene_revision = scene["calibration_revision"]
                    reference_media_id = scene["reference_media_id"]
                rows = get_active_rois(connection, payload.scene_id or "")
                stored_types = {ROIType(row["roi_type"]) for row in rows}
                roi_versions = {row["roi_type"]: int(row["version"]) for row in rows}
                roi_snapshot = [_roi_to_dict(row) for row in rows]
            elif payload.mode is AnalysisMode.TEMPORARY_UPLOAD:
                roi_versions = {roi.roi_type.value: "temporary" for roi in payload.temporary_rois}
                roi_snapshot = [roi.model_dump(mode="json") for roi in payload.temporary_rois]

            try:
                create_analysis_task(
                    connection,
                    task_id=payload.task_id,
                    mode=payload.mode.value,
                    scene_id=payload.scene_id,
                    media_type=payload.media_type.value,
                    media_path=media_path or "",
                    media_id=payload.media_id,
                    requested_risks=payload.requested_risks,
                    roi_snapshot=roi_snapshot,
                    scene_revision=scene_revision,
                    scene_reference_media_id=reference_media_id,
                    temporary_rois=[roi.model_dump(mode="json") for roi in payload.temporary_rois],
                    source_note=payload.source_note.strip(),
                )
                if enqueue:
                    now = utc_now()
                    connection.execute(
                        """UPDATE analysis_task SET run_requested_at=?, updated_at=?
                           WHERE task_id=?""",
                        (now, now, payload.task_id),
                    )
            except sqlite3.IntegrityError as error:
                raise HTTPException(status_code=409, detail="task_id already exists") from error

        missing = payload.missing_rois_by_risk(stored_types)
        return AnalysisResponse(
            task_id=payload.task_id,
            status=TaskStatus.PENDING,
            media_id=payload.media_id,
            media_type=payload.media_type,
            analysis_available=enqueue,
            scene_id=payload.scene_id,
            scene_revision=scene_revision,
            scene_reference_media_id=reference_media_id,
            roi_versions=roi_versions,
            skipped_risks=missing,
            events=[],
        )

    @app.post("/analysis/validate", response_model=AnalysisResponse)
    def validate_analysis_request(payload: AnalysisRequest) -> AnalysisResponse:
        return persist_analysis_task(payload)

    @app.post("/analysis/tasks", response_model=AnalysisResponse, status_code=202)
    def create_analysis_task_endpoint(payload: AnalysisRequest) -> AnalysisResponse:
        if not payload.media_id:
            raise HTTPException(422, "uploaded_media_required")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", payload.task_id):
            raise HTTPException(422, "invalid_task_id")
        result = persist_analysis_task(payload, enqueue=True)
        task_runner.notify()
        return result

    @app.get("/analysis/tasks")
    def list_analysis_tasks(limit: int = Query(default=50, ge=1, le=200)) -> list[dict]:
        with connect(resolved_database) as connection:
            return [
                dict(row) for row in connection.execute(
                    """SELECT task_id, status, media_id, media_type, scene_id, created_at, updated_at,
                              progress_completed, progress_total, error_code
                       FROM analysis_task ORDER BY created_at DESC, task_id LIMIT ?""",
                    (limit,),
                )
            ]

    @app.post("/analysis/tasks/{task_id}/run", status_code=202)
    def run_analysis_task_endpoint(task_id: str) -> dict:
        with connect(resolved_database) as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = get_analysis_task(connection, task_id)
            if row is None:
                raise HTTPException(404, "analysis task not found")
            if not row["media_id"]:
                raise HTTPException(422, "uploaded_media_required")
            if row["status"] not in {"pending", "failed"} or row["run_requested_at"] is not None:
                raise HTTPException(409, "analysis_already_queued_or_finished")
            now = utc_now()
            connection.execute(
                """UPDATE analysis_task SET status='pending', error_code=NULL, run_requested_at=?,
                   updated_at=?, progress_completed=0, progress_total=NULL WHERE task_id=?""",
                (now, now, task_id),
            )
        task_runner.notify()
        return {"task_id": task_id, "status": "pending"}

    @app.get("/analysis/tasks/{task_id}")
    def get_analysis_task_endpoint(task_id: str) -> dict[str, object]:
        with connect(resolved_database) as connection:
            row = get_analysis_task(connection, task_id)
            media = get_task_media(connection, row["media_id"]) if row and row["media_id"] else None
        if row is None:
            raise HTTPException(status_code=404, detail="analysis task not found")
        result = dict(row)
        if result["temporary_rois_json"]:
            result["temporary_rois"] = json.loads(result.pop("temporary_rois_json"))
        else:
            result.pop("temporary_rois_json")
            result["temporary_rois"] = []
        for column, key in [
            ("requested_risks_json", "requested_risks"),
            ("roi_snapshot_json", "roi_snapshot"),
        ]:
            value = result.pop(column)
            result[key] = json.loads(value) if value is not None else None
        snapshot = result.pop("result_json")
        queued = result.pop("run_requested_at")
        result["analysis_available"] = bool(queued or result["status"] != "pending")
        result["media"] = media
        result["input_verified"] = bool(result["media_id"])
        result["skipped_risks"] = None
        if result["roi_snapshot"] is not None and result["requested_risks"] is not None:
            available = {ROIType(roi["roi_type"]) for roi in result["roi_snapshot"]}
            result["skipped_risks"] = {
                risk: sorted(item.value for item in required)
                for risk in result["requested_risks"]
                if (required := missing_required_rois(risk, available))
            }
        result.update(json.loads(snapshot) if snapshot else {"events": [], "frames": []})
        return result

    register_task_record_routes(app, resolved_database, store, get_analysis_task_endpoint)

    return app


app = create_app()
