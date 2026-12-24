"""Bounded, local MP4 decoding using presentation timestamps."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from fractions import Fraction
import math
from pathlib import Path

from .media import MediaStore, MediaValidationError

MAX_VIDEO_UPLOAD_BYTES = 100 * 1024 * 1024
MAX_VIDEO_DURATION_SECONDS = 60
MAX_DECODED_FRAMES = 7_200
MAX_SOURCE_SIDE = 4096
MAX_SOURCE_PIXELS = 4096 * 2160
MAX_EVIDENCE_SIDE = 1920
MAX_EVIDENCE_PIXELS = 1920 * 1080
SAMPLE_HZ = 1


class VideoStore(MediaStore):
    suffix = ".mp4"


@dataclass(frozen=True)
class VideoSample:
    frame_index: int
    time_seconds: float
    rgb: object


@dataclass(frozen=True)
class VideoReader:
    container: object
    stream: object
    duration_seconds: float

    def samples(self, *, sample_hz: int = SAMPLE_HZ):
        if not isinstance(sample_hz, int) or not 1 <= sample_hz <= 10:
            raise ValueError("sample rate must be an integer between 1 and 10")
        start = (
            Fraction(self.container.start_time, 1_000_000)
            if self.container.start_time is not None
            else self.stream.start_time * self.stream.time_base
            if self.stream.start_time is not None and self.stream.time_base is not None
            else None
        )
        next_sample = Fraction(0)
        previous = None
        last_end = None
        for index, frame in enumerate(self.container.decode(self.stream)):
            if index >= MAX_DECODED_FRAMES:
                raise MediaValidationError("video_frame_limit", 413)
            if frame.is_corrupt:
                raise MediaValidationError("video_decode_failed")
            if frame.pts is None or frame.time_base is None:
                continue
            pts = frame.pts * frame.time_base
            if start is None:
                start = pts
            relative = pts - start
            if relative < 0 or (previous is not None and relative <= previous):
                continue
            previous = relative
            last_end = pts + (frame.duration or 0) * frame.time_base
            if relative >= MAX_VIDEO_DURATION_SECONDS:
                raise MediaValidationError("video_duration_limit", 413)
            if relative < next_sample:
                continue
            next_sample = Fraction(math.floor(relative * sample_hz) + 1, sample_hz)
            _validate_dimensions(frame.width, frame.height)
            # Bound evidence size while preserving normalized ROI coordinates.
            scale = min(
                1.0,
                MAX_EVIDENCE_SIDE / max(frame.width, frame.height),
                math.sqrt(MAX_EVIDENCE_PIXELS / (frame.width * frame.height)),
            )
            evidence = frame.reformat(
                width=max(1, int(frame.width * scale)),
                height=max(1, int(frame.height * scale)),
                format="rgb24",
            )
            rgb = evidence.to_ndarray()
            if frame.rotation:
                import numpy as np

                if frame.rotation % 90:
                    raise MediaValidationError("video_rotation_unsupported")
                rgb = np.ascontiguousarray(np.rot90(rgb, k=(frame.rotation // 90) % 4))
            yield VideoSample(index, round(float(relative), 6), rgb)
        if previous is None:
            raise MediaValidationError("video_no_timestamped_frames")
        if (
            self.stream.start_time is not None and self.stream.duration is not None
            and self.stream.time_base is not None
        ):
            expected_end = (self.stream.start_time + self.stream.duration) * self.stream.time_base
            rate = self.stream.average_rate
            tolerance = max(0.25, 3 / float(rate)) if rate else 0.5
            if expected_end - last_end > tolerance:
                raise MediaValidationError("video_decode_incomplete")


def _validate_dimensions(width: int, height: int) -> None:
    if (
        min(width, height) < 1
        or max(width, height) > MAX_SOURCE_SIDE
        or width * height > MAX_SOURCE_PIXELS
    ):
        raise MediaValidationError("video_dimension_limit", 413)


def _deny_external_io(*_args):
    raise OSError("external media references are disabled")


@contextmanager
def open_video(path: Path):
    try:
        import av
    except ImportError as error:
        raise MediaValidationError("video_decoder_unavailable", 503) from error
    try:
        with path.open("rb") as source:
            header = source.read(16)
            if len(header) < 16 or header[4:8] != b"ftyp" or header[8:12] == b"qt  ":
                raise MediaValidationError("invalid_mp4")
            source.seek(0)
            with av.open(
                source,
                format="mp4",
                container_options={"enable_drefs": "0", "use_absolute_path": "0"},
                io_open=_deny_external_io,
            ) as container:
                stream = next(
                    (item for item in container.streams.video
                     if not (item.disposition & item.disposition.attached_pic)),
                    None,
                )
                if stream is None:
                    raise MediaValidationError("video_stream_missing")
                _validate_dimensions(stream.width, stream.height)
                stream.codec_context.thread_count = 2
                rate = stream.average_rate
                if rate is not None and rate > 120:
                    raise MediaValidationError("video_frame_limit", 413)
                stream_duration = (
                    float(stream.duration * stream.time_base)
                    if stream.duration is not None and stream.time_base is not None
                    else 0.0
                )
                container_duration = (container.duration or 0) / 1_000_000
                duration = max(stream_duration, container_duration)
                if duration <= 0 or not math.isfinite(duration):
                    raise MediaValidationError("video_duration_unknown")
                if duration > MAX_VIDEO_DURATION_SECONDS + 1e-6:
                    raise MediaValidationError("video_duration_limit", 413)
                yield VideoReader(container, stream, duration)
    except av.error.FFmpegError as error:
        raise MediaValidationError("video_decode_failed") from error


def iter_samples(path: Path, *, sample_hz: int = SAMPLE_HZ):
    """Return decoded RGB evidence at actual elapsed presentation times."""
    with open_video(path) as reader:
        yield from reader.samples(sample_hz=sample_hz)
