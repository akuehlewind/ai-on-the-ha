"""Read a gauge whose scale is known."""

from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image

from .face import CENTER, RADIUS, FaceError, Mask, align, to_dial, warp
from .needle import (
    BINS,
    DISTANCES,
    Direction,
    Pixels,
    another_needle,
    contrast,
    covered,
    learn,
    locate,
    search,
)
from .scale import Scale, difference

CLEAR_NEEDLE = 0.6
# A second hand, for example for the highest value, gives a lower margin than a shadow does.
CLEAR_MARGIN = 0.45
# The short end of the same needle often looks similar to its tip.
CLEAR_END = 0.3
# A typed value may differ from the needle by reading and rounding errors.
TYPED_TOLERANCE = 0.05

FACE_UNCLEAR = "The gauge could not be found clearly in the photo."
NEEDLE_UNCLEAR = "The needle is not clearly visible."
OFF_SCALE = "The needle does not point to the scale."


@dataclass(frozen=True)
class Result:
    value: float | None
    angle: float | None
    reason: str
    score: float = 0.0
    margin: float = 0.0


def pixels(image: Image.Image) -> Pixels:
    return np.asarray(image.convert("RGB"), dtype=np.float32)


def open_places(visible: Mask, blown: Mask) -> Mask:
    """Leave out reflections and parts outside the photo."""
    angles = np.radians(np.arange(BINS) * 360 / BINS)
    x = np.rint(CENTER[0] + RADIUS * np.outer(np.sin(angles), DISTANCES)).astype(int)
    y = np.rint(CENTER[1] - RADIUS * np.outer(np.cos(angles), DISTANCES)).astype(int)
    limit = visible.shape[0] - 1
    x, y = x.clip(0, limit), y.clip(0, limit)
    return np.asarray(visible[y, x] & ~blown[y, x])


def old_needle(angle: float) -> Mask:
    """Return the places that the needle covers in the reference photo."""
    # Close to the center, it covers a wider angle.
    width = np.degrees(0.05 / DISTANCES)
    turns = np.arange(BINS)[:, None] * 360 / BINS - angle
    tip, end = np.abs((turns + 180) % 360 - 180), np.abs(turns % 360 - 180)
    return np.asarray((tip <= np.maximum(5, width)) | (end <= np.maximum(9, width)))


def print_places(static: Pixels) -> Mask:
    printed = np.abs(static).max(axis=2) > 0.12
    return np.asarray(np.maximum.reduce([np.roll(printed, i, axis=0) for i in (-2, -1, 0, 1, 2)]))


def overexposed(image: Pixels) -> Mask:
    """Find reflections. White paper in a bright photo is no reflection."""
    white = (image.min(axis=2) > 250).astype(np.uint8)
    white = cv2.morphologyEx(white, cv2.MORPH_OPEN, np.ones((9, 9), np.uint8))
    if white.mean() > 0.35:
        return np.zeros(white.shape, dtype=bool)
    # A needle in front of a reflection is dark and stays visible, up to its very edge.
    near = cv2.dilate(white, np.ones((9, 9), np.uint8)) > 0
    return np.asarray(near & (image.min(axis=2) > 200))


def reference_needle(image: Image.Image, scale: Scale, value: float | None) -> Direction | None:
    """Find the needle in the reference photo, near a typed value if there is one."""
    dial = warp(pixels(image), to_dial(scale))
    strip = contrast(dial, CENTER, RADIUS)
    if value is None:
        return search(strip)
    within = max(4.0, TYPED_TOLERANCE * scale.sweep)
    return search(strip, scale.angle(value), within)


def read(photo: Image.Image, reference: Image.Image, scale: Scale, needle_angle: float) -> Result:
    """Return no value unless the dial and the needle are both beyond doubt."""
    try:
        known, dial, visible = align(pixels(reference), pixels(photo), scale, needle_angle)
    except FaceError:
        return Result(None, None, FACE_UNCLEAR)
    static = contrast(known, CENTER, RADIUS)
    needle = learn(static, needle_angle)
    free, old = open_places(visible, overexposed(dial)), old_needle(needle_angle)
    usable = (free & (old | ~print_places(static))).astype(np.float32)
    strip = contrast(dial, CENTER, RADIUS)
    found = locate(strip, needle, usable, static)
    opposite = found.opposite_margin
    if opposite is None:
        # The tip cannot be where there is no scale.
        opposite = 0.0 if scale.value((found.angle + 180) % 360) is not None else 1.0
    if (
        found.score < CLEAR_NEEDLE
        or found.margin < CLEAR_MARGIN
        or opposite < CLEAR_END
        or covered(strip, static, free & ~old, found.angle)
        or (
            abs(difference(found.angle, needle_angle)) < 15
            and another_needle(strip, static, usable, needle_angle, found.angle)
        )
    ):
        return Result(None, None, NEEDLE_UNCLEAR, found.score, found.margin)
    value = scale.value(found.angle)
    if value is None:
        return Result(None, found.angle, OFF_SCALE, found.score, found.margin)
    return Result(value, found.angle, "", found.score, found.margin)


__all__ = ["Result", "difference", "read", "reference_needle"]
