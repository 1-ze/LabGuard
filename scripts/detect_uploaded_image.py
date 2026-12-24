"""Trusted offline worker: normalized PNG bytes in, bounded JSON out."""
import hashlib
from io import BytesIO
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def main():
    import numpy as np
    from PIL import Image
    from labguard.detection import LocalObjectDetector

    data = sys.stdin.buffer.read(10 * 1024**2 + 1)
    if not data or len(data) > 10 * 1024**2:
        raise ValueError("worker input size limit")
    with Image.open(BytesIO(data), formats=["PNG"]) as image:
        if image.width * image.height > 16_000_000 or max(image.size) > 8192:
            raise ValueError("worker image dimension limit")
        if getattr(image, "n_frames", 1) != 1:
            raise ValueError("worker requires a still PNG")
        image.load()
        if "A" in image.getbands() or "transparency" in image.info:
            rgba = image.convert("RGBA")
            background = Image.new("RGBA", rgba.size, "white")
            rgb = Image.alpha_composite(background, rgba).convert("RGB")
            transform = "alpha_on_white"
        else:
            rgb = image.convert("RGB")
            transform = "rgb"
        detector = LocalObjectDetector(ROOT / "models/yolov10n_onnx/yolov10n.onnx")
        result = detector.detect_rgb(np.array(rgb))
    result.update(model=detector.metadata, input_sha256=hashlib.sha256(data).hexdigest(),
                  input_transform=transform)
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8"))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # Do not emit source paths, image data, environment variables or fake results.
        sys.stderr.write("local_object_worker_failed\n")
        raise SystemExit(1)
