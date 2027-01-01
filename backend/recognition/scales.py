"""Find dials by the numbers around a red needle, without a printed rim."""

from functools import lru_cache
from math import cos, hypot, radians, sin

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

Gray = np.typing.NDArray[np.uint8]
Circle = tuple[float, float, float]

SIZE = 96
# A false match still shares some strokes with a scale, but rarely more than this.
SIMILAR = 0.2


@lru_cache(maxsize=1)
def scale_faces() -> tuple[np.ndarray, ...]:
    """Draw 0-9 scales, numbered clockwise and counterclockwise, as light ink."""
    faces = []
    for direction in (1, -1):
        for reach in (31, 34):
            for size in (13, 17):
                face = Image.new("L", (SIZE, SIZE))
                pen = ImageDraw.Draw(face)
                for digit in range(10):
                    angle = radians(36 * digit * direction)
                    pen.text(
                        (48 + reach * sin(angle), 48 - reach * cos(angle)),
                        str(digit),
                        font=ImageFont.load_default(size=size),
                        fill=255,
                        anchor="mm",
                    )
                faces.append(cv2.GaussianBlur(np.asarray(face).astype(np.float32), (0, 0), 1.6))
    return tuple(faces)


def numbered_ring() -> np.ndarray:
    """Tell which pixels of a dial face belong to the numbers."""
    y, x = np.ogrid[:SIZE, :SIZE]
    distance = np.hypot(x - 47.5, y - 47.5)
    return np.asarray((distance > 23) & (distance < 42))


def _needles(image: Image.Image) -> tuple[list[tuple[float, float, float]], np.ndarray]:
    """Return middle and length of everything that is redder than the meter, and its pixels."""
    rgb = np.asarray(image.convert("RGB")).astype(np.float32)
    # Measure against the brightest paper, so that a dark photo shows the same needles.
    paper = max(1.0, float(np.percentile(rgb.max(axis=2), 95)))
    rgb = cv2.GaussianBlur(rgb / paper, (0, 0), 1.5) + 0.03
    lit = rgb.max(axis=2) > 0.22
    if not lit.any():
        return [], lit
    # Colored light tints the whole photo, so the usual color of the meter is the measure.
    red = np.ones(lit.shape, bool)
    for other, share in ((1, 1.5), (2, 1.25)):
        ratio = rgb[..., 0] / rgb[..., other]
        red &= ratio > share * np.median(ratio[lit])
    mask = cv2.morphologyEx((red & lit).astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    long_side = max(image.size)
    needles = [
        (float(x + w / 2), float(y + h / 2), float(max(w, h)))
        for x, y, w, h, area in stats[1:]
        if 0.03 * long_side < max(w, h) < 0.16 * long_side and area > 0.15 * max(w, h) ** 2
    ]
    return sorted(needles, key=lambda needle: needle[2], reverse=True)[:12], mask > 0


def _match(ink: Gray, needle: tuple[float, float, float], radius: float) -> tuple[float, Circle]:
    """Return how well a scale of this size fits around the needle, and where."""
    x, y, length = needle
    zoom = SIZE / 2 / radius
    # The needle reaches from the hub to one side, so the hub is not in its middle.
    half = int(radius + 0.35 * length)
    patch = cv2.getRectSubPix(ink, (2 * half, 2 * half), (x, y))
    side = round(2 * half * zoom)
    exact = side / (2 * half)
    method = cv2.INTER_AREA if zoom < 1 else cv2.INTER_LINEAR
    patch = cv2.resize(patch.astype(np.float32), (side, side), interpolation=method)
    patch = cv2.GaussianBlur(patch, (0, 0), 1.6)
    best = (0.0, (x, y, radius))
    for face in scale_faces():
        ring = numbered_ring().astype(np.float32)
        match = cv2.matchTemplate(patch, face, cv2.TM_CCOEFF_NORMED, mask=ring)
        _, score, _, (left, top) = cv2.minMaxLoc(np.nan_to_num(match, posinf=0, neginf=0))
        if score > best[0]:
            best = (
                float(score),
                (x - half + (left + 48.5) / exact, y - half + (top + 48.5) / exact, radius),
            )
    return best


def find_numbered_dials(image: Image.Image, ink: Gray) -> tuple[list[Circle], float]:
    """Return equal dials in an upright photo and how similar their numbers are to a scale."""
    needles, red = _needles(image)
    # The needles of a meter have one length. A red wheel or a label beside them has another.
    groups = [[n for n in needles if abs(n[2] / first[2] - 1) < 0.14] for first in needles]
    group = max(groups, key=len, default=[])
    if len(group) < 2:
        return [], 0.0
    # A wide needle is darker than the numbers and would pull the scale towards itself.
    covered = cv2.dilate(red.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    paper = np.median(ink[ink < 128]) if (ink < 128).any() else 0
    ink = np.where(covered, paper, ink).astype(np.uint8)
    length = float(np.median([needle[2] for needle in group]))
    sizes = [
        [_match(ink, needle, radius) for needle in group]
        for radius in length * np.arange(0.65, 1.2, 0.03)
        if 2 * int(radius + 0.35 * length) * SIZE / 2 / radius > SIZE + 1
    ]
    found = max(sizes, key=lambda matches: sum(score for score, _ in matches))
    usual = found[0][1][2]
    # A camera seldom looks straight at the meter, so the dials differ a little.
    found = [
        max(_match(ink, needle, usual * share) for share in (0.95, 0.975, 1, 1.025, 1.05))
        for needle in group
    ]
    dials: list[Circle] = []
    for score, (x, y, radius) in sorted(found, reverse=True):
        if score >= SIMILAR and all(hypot(x - a, y - b) > 1.6 * radius for a, b, _ in dials):
            dials.append((x, y, float(radius)))
    similarity = float(np.median([score for score, _ in found]))
    return (dials, similarity) if len(dials) >= 2 and similarity >= 0.26 else ([], 0.0)
