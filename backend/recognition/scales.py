"""Find dials by the numbers around a red needle, without a printed rim."""

from functools import lru_cache
from math import cos, hypot, radians, sin

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

Gray = np.typing.NDArray[np.uint8]
Circle = tuple[float, float, float]
# Middle, length, direction in degrees, and how much redder it is than the meter.
Needle = tuple[float, float, float, float, float]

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


def _needles(image: Image.Image) -> tuple[list[Needle], np.ndarray]:
    """Return everything that is redder than the meter as needles, and its pixels."""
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
    # Blue is the noisiest color of a camera, so green alone tells how red something is.
    ratio = rgb[..., 0] / rgb[..., 1]
    redder = ratio / np.median(ratio[lit]) - 1
    bright = cv2.morphologyEx((red & lit).astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3)))
    # The tip of a needle can lie in the shadow of the rim and is still red there.
    lit = rgb.max(axis=2) > 0.13
    mask = cv2.morphologyEx((red & lit).astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3)))
    long_side = max(image.size)
    needles: list[Needle] = []
    for outline in cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0]:
        # A needle has one length, wherever it points. An upright frame around it is shorter when
        # it points to a corner.
        (middle_x, middle_y), (width, height), turn = cv2.minAreaRect(outline)
        length = max(width, height) + 1
        if 0.03 * long_side < length < 0.16 * long_side:
            x, y, w, h = cv2.boundingRect(outline)
            inside = mask[y : y + h, x : x + w] > 0
            if np.count_nonzero(inside) > 0.15 * length**2:
                direction = turn if width >= height else turn + 90
                color = float(np.median(redder[y : y + h, x : x + w][inside]))
                needles.append((middle_x, middle_y, length, direction, color))
    return sorted(needles, key=lambda needle: needle[2], reverse=True)[:12], bright > 0


def _match(ink: Gray, needle: Needle, radius: float) -> tuple[float, Circle]:
    """Return how well a scale of this size fits around the needle, and where."""
    x, y, length, direction, _ = needle
    zoom = SIZE / 2 / radius
    # The needle reaches from the hub to one side, so the hub is not in its middle.
    half = int(radius + 0.35 * length)
    patch = cv2.getRectSubPix(ink, (2 * half, 2 * half), (x, y))
    side = round(2 * half * zoom)
    exact = side / (2 * half)
    method = cv2.INTER_AREA if zoom < 1 else cv2.INTER_LINEAR
    patch = cv2.resize(patch.astype(np.float32), (side, side), interpolation=method)
    patch = cv2.GaussianBlur(patch, (0, 0), 1.6)
    # A scale that is turned by one number looks similar beside the needle, but the hub lies on
    # the needle. Seen from the side, the numbers on the glass move a little.
    down, right = np.indices((side - SIZE + 1, side - SIZE + 1))
    across = (right + 48.5) / exact - half, (down + 48.5) / exact - half
    off = np.abs(across[1] * cos(radians(direction)) - across[0] * sin(radians(direction)))
    allowed = off < 0.17 * length
    best = (0.0, (x, y, radius))
    for face in scale_faces():
        ring = numbered_ring().astype(np.float32)
        match = cv2.matchTemplate(patch, face, cv2.TM_CCOEFF_NORMED, mask=ring)
        _, score, _, (left, top) = cv2.minMaxLoc(
            np.where(allowed, np.nan_to_num(match, posinf=0, neginf=0), 0)
        )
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
    groups = [[n for n in needles if abs(n[2] / first[2] - 1) < 0.16] for first in needles]
    group = max(groups, key=len, default=[])
    # They also have one color. The light of a lamp can be as long, but it is paler.
    group = [n for n in group if n[4] > 0.67 * np.median([other[4] for other in group])]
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
    # A camera seldom looks straight at the meter, so the dials differ a little in size. That does
    # not move them.
    found = []
    for needle in group:
        first = _match(ink, needle, usual)
        other = [_match(ink, needle, usual * share) for share in (0.95, 0.975, 1.025, 1.05)]
        near = [m for m in other if hypot(m[1][0] - first[1][0], m[1][1] - first[1][1]) < usual / 8]
        found.append(max([first, *near]))
    dials: list[Circle] = []
    for score, (x, y, radius) in sorted(found, reverse=True):
        if score >= SIMILAR and all(hypot(x - a, y - b) > 1.6 * radius for a, b, _ in dials):
            dials.append((x, y, float(radius)))
    similarity = float(np.median([score for score, _ in found]))
    return (dials, similarity) if len(dials) >= 2 and similarity >= 0.26 else ([], 0.0)
