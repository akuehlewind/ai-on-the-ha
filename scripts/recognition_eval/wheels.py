"""A reject-capable synthetic whole-glyph reader for isolated wheel windows."""

from functools import lru_cache

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from scripts.wheel_dataset import STYLES, wheel


def glyph(image: Image.Image) -> np.ndarray | None:
    gray = np.asarray(image.convert("L").resize((48, 64)))
    if np.ptp(gray) < 32:
        return None
    _, ink = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    if np.median(ink) == 255:
        ink = 255 - ink
    count, labels, stats, centers = cv2.connectedComponentsWithStats(ink)
    possible = []
    for i in range(1, count):
        x, y, w, h, area = stats[i]
        cx, cy = centers[i]
        if h >= 23 and area >= 50 and 10 <= cx <= 38 and 15 <= cy <= 49 and w < 47 and h < 63:
            possible.append(i)
    if len(possible) != 1:
        return None
    i = possible[0]
    x, y, w, h, _ = stats[i]
    if y <= 1 or y + h >= 63:
        return None
    mask = (labels[y : y + h, x : x + w] == i).astype(np.float32)
    return cv2.resize(mask, (18, 28), interpolation=cv2.INTER_AREA).ravel()


@lru_cache(maxsize=1)
def bank():
    vectors = []
    labels = []
    for d in range(10):
        images = [
            wheel(d, p, style) for style in STYLES if style.startswith("train") for p in (0, 5)
        ]
        for stroke in (0, 1):
            tile = Image.new("L", (48, 64), 255)
            ImageDraw.Draw(tile).text(
                (24, 32),
                str(d),
                font=ImageFont.load_default(size=48),
                anchor="mm",
                fill=0,
                stroke_width=stroke,
            )
            images.append(tile)
        for im in images:
            v = glyph(im)
            if v is not None:
                labels.append(d)
                vectors.append(v)
    return np.stack(vectors), np.asarray(labels)


def wheel_candidate(image: Image.Image) -> int | None:
    vector = glyph(image)
    if vector is None:
        return None
    vectors, labels = bank()
    distances = np.mean(abs(vectors - vector), axis=1)
    ranked = sorted((distances[labels == d].min(), d) for d in range(10))
    (best, digit), (second, _) = ranked[:2]
    return digit if best <= 0.18 and second - best >= 0.035 else None
