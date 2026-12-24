"""Run only after independent review and freeze; never infers reference labels."""

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from labguard.evaluation import evaluate_frozen


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--reference", required=True, type=Path)
    parser.add_argument("--predictions", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    raw = args.reference.read_bytes()
    result = evaluate_frozen(
        json.loads(raw), json.loads(args.predictions.read_text(encoding="utf-8"))
    )
    result["reference_file_sha256"] = hashlib.sha256(raw).hexdigest()
    result["predictions_file_sha256"] = hashlib.sha256(args.predictions.read_bytes()).hexdigest()
    with args.output.open("x", encoding="utf-8") as target:
        json.dump(result, target, ensure_ascii=False, indent=2)
    print("Saved", args.output, "images", result["image_count"])


if __name__ == "__main__":
    main()
