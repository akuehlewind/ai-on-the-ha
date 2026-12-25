"""Experimental cell readers evaluated offline before any production rollout."""

from math import atan2, degrees

import cv2
import numpy as np
from PIL import Image

from backend.recognition.segments import _PATTERNS


def segments(image: Image.Image) -> int | None:
    if image.width < 30 or image.height < 50:
        return None
    gray = np.asarray(image.convert("L").resize((40, 72)), dtype=float)
    background = np.median(gray[18:54, 15:25])
    # Search a narrow band perpendicular to the expected segment direction.
    bands = (
        (12, 1, 29, 14),
        (25, 12, 39, 30),
        (25, 40, 39, 59),
        (12, 57, 29, 71),
        (1, 40, 15, 59),
        (1, 12, 15, 30),
        (12, 28, 29, 43),
    )
    results = set()
    for polarity in (1, -1):
        ink = (background - gray) * polarity
        strengths = []
        for index, (left, top, right, bottom) in enumerate(bands):
            axis = 1 if index in (0, 3, 6) else 0
            scan = ink[top:bottom, left:right].mean(axis=axis)
            strengths.append(np.percentile(scan, 85))
        peak = max(strengths)
        if peak < 16:
            continue
        for digit, pattern in _PATTERNS.items():
            if all(
                level > max(12, peak * 0.40) if active else level < max(6, peak * 0.22)
                for level, active in zip(strengths, pattern, strict=True)
            ):
                results.add(digit)
    return results.pop() if len(results) == 1 else None


def red_needle(image: Image.Image) -> int | None:
    """Find a connected red needle with a distinct pivot and one dominant tip."""
    rgb = np.asarray(image.convert("RGB").resize((100, 100)), dtype=float)
    red = rgb[:, :, 0] - np.maximum(rgb[:, :, 1], rgb[:, :, 2])
    yy, xx = np.ogrid[:100, :100]
    distance = (xx - 50) ** 2 + (yy - 50) ** 2
    disk = distance < 45**2
    ink = (disk & (red > max(12, np.percentile(red[disk], 95) * 0.45))).astype(np.uint8)
    interior = cv2.distanceTransform(ink, cv2.DIST_L2, 5)
    interior[distance > 13**2] = 0
    cy, cx = np.unravel_index(interior.argmax(), interior.shape)
    radius = interior[cy, cx]
    if not 4 <= radius <= 23:
        return None
    _, labels = cv2.connectedComponents(ink)
    y, x = np.where(labels == labels[cy, cx])
    dx, dy = x - cx, cy - y
    length = np.hypot(dx, dy)
    tip = length > max(1.35 * radius, np.percentile(length, 86))
    if tip.sum() < 12 or length.max() < 1.65 * radius:
        return None
    vx, vy = dx[tip].sum(), dy[tip].sum()
    if np.hypot(vx, vy) < 0.94 * length[tip].sum():
        return None
    return round(degrees(atan2(vx, vy))) % 360
