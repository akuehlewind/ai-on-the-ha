"""Evaluate VisionState wheels-v3 on the labeled wheel crops in development.json."""

import argparse
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

MODEL_SHA256 = "2f992ef69f80b2bc14d268ad24ffc57ab12628af35c09361ce21b76060cfc663"


def cell_input(image, box, width):
    darkest_channel = np.asarray(image.crop(box)).min(axis=2)
    cell = Image.fromarray(darkest_channel).resize((width, 48), Image.Resampling.BILINEAR)
    normalized = np.asarray(ImageOps.autocontrast(cell, cutoff=1), dtype=np.float32) / 255
    return normalized[None, None, :, :]


def evaluate(model, originals):
    if hashlib.sha256(model.read_bytes()).hexdigest() != MODEL_SHA256:
        raise ValueError("Expected the published wheels-v3 checkpoint")
    net = cv2.dnn.readNetFromONNX(str(model))
    manifest = Path(__file__).with_name("development.json")
    for case in json.loads(manifest.read_text()):
        if case["reader"] != "wheel":
            continue
        path = originals / case["file"]
        if hashlib.sha256(path.read_bytes()).hexdigest() != case["sha256"]:
            raise ValueError(f"Original image differs from the manifest: {path.name}")
        with Image.open(path) as original:
            image = (
                ImageOps.exif_transpose(original)
                .convert("RGB")
                .rotate(case["rotation"], expand=True)
            )
        digits = []
        for left, top, right, bottom in case["boxes"]:
            margin = (right - left) / 2
            context = (round(left - margin), top, round(right + margin), bottom)
            net.setInput(cell_input(image, (left, top, right, bottom), 32), "cells")
            net.setInput(cell_input(image, context, 64), "context")
            phase = int(net.forward("logits").argmax())
            digits.append(str(((phase + 5) // 10) % 10))
        print(path.name, case["expected"], "".join(digits), sep="\t")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("originals", type=Path)
    args = parser.parse_args()
    evaluate(args.model, args.originals)
