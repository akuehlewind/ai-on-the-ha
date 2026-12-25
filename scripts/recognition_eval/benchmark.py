"""Evaluate calibrated photo regions. Invoke as python -m scripts.recognition_eval.benchmark."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from backend.recognition.dial import pointer_angle
from backend.recognition.segments import read_segments
from backend.recognition.templates import read_printed_digit, split_wheel
from scripts.recognition_eval.candidates import red_needle, segments
from scripts.recognition_eval.wheels import wheel_candidate
from scripts.wheel_dataset import feature


def score(expected, observed, kind):
    if kind == "blank":
        return {"negative": "rejected" if all(n is None for n in observed) else "false output"}
    correct = wrong = rejected = 0
    for target, actual in zip(expected, observed, strict=True):
        if target is None or target == "?":
            continue
        if actual is None:
            rejected += 1
        elif (
            abs((actual - int(target) + 180) % 360 - 180) <= 10
            if kind == "dial"
            else actual == int(target)
        ):
            correct += 1
        else:
            wrong += 1
    complete = (
        "unscored"
        if correct + wrong + rejected < len(expected)
        else ("abstain" if rejected else "wrong" if wrong else "correct")
    )
    return dict(correct=correct, wrong=wrong, abstain=rejected, region_group=complete)


def evaluate(directory, manifest, templates):
    with np.load(templates, allow_pickle=False) as data:
        features, labels = data["features"], data["labels"]
    for entry in json.loads(manifest.read_text()):
        path = directory / entry["file"]
        if hashlib.sha256(path.read_bytes()).hexdigest() != entry["sha256"]:
            raise ValueError(f"Original file differs: {path}")
        with Image.open(path) as raw:
            image = (
                ImageOps.exif_transpose(raw).convert("RGB").rotate(entry["rotation"], expand=True)
            )
        base, candidate, nearest_only = [], [], []
        kind = entry["reader"]
        for box in entry["boxes"]:
            roi = image.crop(box)
            if kind == "wheel":
                base.append(None if split_wheel(roi) else read_printed_digit(roi))
                nearest = int(np.argmax(features @ feature(roi.convert("L"))))
                nearest_only.append(int(labels[nearest, 0]))
                candidate.append(None if split_wheel(roi) else wheel_candidate(roi))
            elif kind == "dial":
                base.append(pointer_angle(roi))
                candidate.append(red_needle(roi))
            elif kind in ("lcd", "blank"):
                base.append(read_segments(roi))
                candidate.append(segments(roi))
            else:
                raise ValueError(kind)
        yield {
            "file": entry["file"],
            "reader": kind,
            "expected": entry["expected"],
            "baseline": base,
            "experimental": candidate,
            "baseline_score": score(entry["expected"], base, kind),
            **(
                {"synthetic_nearest_score": score(entry["expected"], nearest_only, kind)}
                if nearest_only
                else {}
            ),
            "experimental_score": score(entry["expected"], candidate, kind),
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("originals", type=Path)
    parser.add_argument("templates", type=Path)
    parser.add_argument(
        "--manifest", type=Path, default=Path(__file__).with_name("development.json")
    )
    args = parser.parse_args()
    print(json.dumps(list(evaluate(args.originals, args.manifest, args.templates)), indent=2))
