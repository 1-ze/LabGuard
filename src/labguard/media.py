"""Bounded image decoding and metadata-free local PNG storage."""

from __future__ import annotations

import hashlib
import re
import warnings
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_IMAGE_PIXELS = 16_000_000
MAX_IMAGE_SIDE = 8192
SUPPORTED_MIME_TYPES = {"image/jpeg": "JPEG", "image/png": "PNG"}


class MediaValidationError(ValueError):
    def __init__(self, code: str, status_code: int = 422):
        super().__init__(code)
        self.code = code
        self.status_code = status_code


@dataclass(frozen=True)
class PreparedImage:
    data: bytes
    width: int
    height: int
    sha256: str


def prepare_rgb_frame(rgb) -> PreparedImage:
    """Encode locally decoded RGB pixels without container metadata."""
    frame = Image.fromarray(rgb)
    output = BytesIO()
    frame.save(output, format="PNG", compress_level=1)
    encoded = output.getvalue()
    if len(encoded) > MAX_UPLOAD_BYTES:
        raise MediaValidationError("normalized_image_too_large", 413)
    return PreparedImage(encoded, frame.width, frame.height, hashlib.sha256(encoded).hexdigest())


def prepare_image(
    data: bytes,
    content_type: str,
    *,
    max_bytes: int = MAX_UPLOAD_BYTES,
    max_pixels: int = MAX_IMAGE_PIXELS,
) -> PreparedImage:
    if content_type not in SUPPORTED_MIME_TYPES:
        raise MediaValidationError("unsupported_media_type", 415)
    if not data:
        raise MediaValidationError("empty_image")
    if len(data) > max_bytes:
        raise MediaValidationError("image_too_large", 413)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            # verify() and a second full decode catch truncated or corrupt data.
            with Image.open(BytesIO(data), formats=["JPEG", "PNG"]) as probe:
                if probe.format != SUPPORTED_MIME_TYPES[content_type]:
                    raise MediaValidationError("content_type_mismatch", 415)
                if probe.width * probe.height > max_pixels:
                    raise MediaValidationError("image_pixel_limit", 413)
                if max(probe.size) > MAX_IMAGE_SIDE:
                    raise MediaValidationError("image_dimension_limit", 413)
                if getattr(probe, "n_frames", 1) != 1:
                    raise MediaValidationError("animated_image_not_supported", 415)
                probe.verify()
            with Image.open(BytesIO(data), formats=["JPEG", "PNG"]) as source:
                source.load()
                oriented = ImageOps.exif_transpose(source)
                mode = (
                    "RGBA" if "A" in oriented.getbands() or "transparency" in source.info else "RGB"
                )
                converted = oriented.convert(mode)
                # A fresh pixel-only image cannot inherit EXIF/GPS/text metadata.
                clean = Image.new(mode, converted.size)
                clean.paste(converted)
                output = BytesIO()
                clean.save(output, format="PNG")
                encoded = output.getvalue()
                if len(encoded) > max_bytes:
                    raise MediaValidationError("normalized_image_too_large", 413)
                return PreparedImage(
                    encoded, clean.width, clean.height, hashlib.sha256(encoded).hexdigest()
                )
    except MediaValidationError:
        raise
    except (Image.DecompressionBombWarning, Image.DecompressionBombError) as error:
        raise MediaValidationError("image_pixel_limit", 413) from error
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as error:
        raise MediaValidationError("invalid_image") from error


class MediaStore:
    suffix: str

    def __init__(self, directory: Path):
        self.directory = directory.resolve()

    def path_for(self, media_id: str) -> Path:
        if not re.fullmatch(r"[a-f0-9]{32}", media_id):
            raise MediaValidationError("invalid_media_id", 404)
        candidate = self.directory / (media_id + self.suffix)
        if candidate.resolve().parent != self.directory:
            raise MediaValidationError("invalid_media_path", 404)
        return candidate


class ImageStore(MediaStore):
    suffix = ".png"

    def save(self, image: PreparedImage) -> tuple[str, Path]:
        self.directory.mkdir(parents=True, exist_ok=True)
        media_id = uuid4().hex
        path = self.path_for(media_id)
        # Exclusive creation prevents overwriting any existing user file.
        created = False
        try:
            with path.open("xb") as output:
                created = True
                output.write(image.data)
        except Exception:
            if created and path.is_file():
                path.unlink()
            raise
        return media_id, path
