"""Register reading areas using fixed landmarks on the meter face."""

from dataclasses import dataclass
from math import atan2, cos, degrees, radians, sin
from typing import Any

import cv2
import numpy as np
from numpy.typing import NDArray
from PIL import Image, ImageChops, ImageStat

RADIUS = 12
# Smaller turns are hardly visible, and turning the photo would add dark corners.
MIN_TURN = 3

Transform = NDArray[Any]


class AlignmentError(ValueError):
    pass


@dataclass(frozen=True)
class Area:
    id: str
    label: str
    x: int
    y: int
    width: int
    height: int
    kind: str
    decimal_place: int
    zero_degrees: int = 0
    clockwise: bool = True

    def box(self, dx: int = 0, dy: int = 0) -> tuple[int, int, int, int]:
        return self.x + dx, self.y + dy, self.x + dx + self.width, self.y + dy + self.height

    def inside(self, image: Image.Image, dx: int, dy: int) -> bool:
        left, top, right, bottom = self.box(dx, dy)
        return 0 <= left < right <= image.width and 0 <= top < bottom <= image.height


def match(reference: Image.Image, photo: Image.Image, area: Area) -> tuple[int, int]:
    if not (12 <= area.width <= 96 and 12 <= area.height <= 96):
        raise AlignmentError("Use a landmark between 12 and 96 pixels on each side.")
    target = reference.crop(area.box()).convert("L")
    if ImageStat.Stat(target).stddev[0] < 25:
        raise AlignmentError("Choose a landmark with stronger contrast.")
    scores = []
    # Convert only the search window, even for full-resolution source photos.
    x, y, r, b = area.box()
    window = photo.crop((x - RADIUS, y - RADIUS, r + RADIUS, b + RADIUS)).convert("L")
    for j in range(2 * RADIUS + 1):
        for i in range(2 * RADIUS + 1):
            if not area.inside(photo, i - RADIUS, j - RADIUS):
                continue
            patch = window.crop((i, j, i + area.width, j + area.height))
            diff = ImageChops.difference(target, patch)
            scores.append(
                (sum(diff.tobytes()) / (area.width * area.height), i - RADIUS, j - RADIUS)
            )
    best, dx, dy = min(scores)
    if best > 20 or any(
        score < best + 5 and max(abs(a - dx), abs(b - dy)) > 1 for score, a, b in scores
    ):
        raise AlignmentError("Landmark missing or ambiguous. Check the camera position.")
    return dx, dy


def align(reference: Image.Image, photo: Image.Image, areas: tuple[Area, ...]) -> tuple[int, int]:
    if reference.size != photo.size or not all(a.inside(reference, 0, 0) for a in areas):
        raise AlignmentError("Check the reference size and reading areas.")
    anchors = [a for a in areas if a.kind == "anchor"]
    if not anchors:
        return 0, 0
    if len(anchors) != 2 or len(areas) == 2:
        raise AlignmentError("Use two fixed landmarks and at least one reading area.")
    first, second = anchors
    for anchor in anchors:
        x, y, r, b = anchor.box()
        for other in areas:
            if other is anchor:
                continue
            left, top, right, bottom = other.box()
            if x < right and left < r and y < bottom and top < b:
                raise AlignmentError("Keep landmarks separate from all other areas.")
    if max(abs(first.x - second.x), abs(first.y - second.y)) < max(32, min(photo.size) // 4):
        raise AlignmentError("Choose landmarks farther apart.")
    dx, dy = match(reference, photo, first)
    if match(reference, photo, second) != (dx, dy):
        raise AlignmentError("Landmarks moved differently. Check camera rotation.")
    if not all(a.inside(photo, dx, dy) for a in areas):
        raise AlignmentError("A reading area moved outside the photo.")
    return dx, dy


def registration_transform(
    reference: Image.Image, photo: Image.Image, areas: tuple[Area, ...], *, force: bool = False
) -> np.ndarray | None:
    """Find the transform from reference coordinates into the current photo."""
    if (
        reference is photo
        or any(a.kind == "anchor" for a in areas)
        or (not force and not any(a.kind == "dial" and a.width >= 40 for a in areas))
    ):
        return None
    factor = min(1.0, 800 / max(reference.size))
    size = (round(reference.width * factor), round(reference.height * factor))
    detector = cv2.SIFT.create(nfeatures=1200)
    mask = np.full(size[::-1], 255, dtype=np.uint8)
    for area in areas:
        x, y, r, b = (round(v * factor) for v in area.box())
        mask[y : b + 1, x : r + 1] = 0

    def gray_image(image: Image.Image) -> np.typing.NDArray[np.uint8]:
        return np.asarray(image.convert("L").resize(size, Image.Resampling.BILINEAR))

    known, desc = detector.detectAndCompute(gray_image(reference), mask)
    found, query = detector.detectAndCompute(gray_image(photo), None)
    if desc is None or query is None or len(query) < 2:
        raise AlignmentError("Insufficient landmarks on the meter face.")
    pairs = [
        a for a, b in cv2.BFMatcher().knnMatch(desc, query, k=2) if a.distance < 0.72 * b.distance
    ]
    if len(pairs) < 12:
        raise AlignmentError("Meter face not found in the photo.")
    src = np.asarray([known[m.queryIdx].pt for m in pairs], dtype=np.float32) / factor
    dst = np.asarray([found[m.trainIdx].pt for m in pairs], dtype=np.float32) / factor
    matrix, hits = cv2.estimateAffinePartial2D(src, dst, ransacReprojThreshold=3 / factor)
    if (
        matrix is None
        or hits.sum() < max(12, 0.5 * len(pairs))
        or not 0.70 <= np.linalg.norm(matrix[0, :2]) <= 1.4
    ):
        raise AlignmentError("Inconsistent meter face landmarks.")
    points = src[hits.ravel().astype(bool)]
    if cv2.contourArea(cv2.convexHull(points)) < 0.025 * reference.width * reference.height:
        raise AlignmentError("Meter face landmarks are too close together.")
    for area in areas:
        x, y, r, b = area.box()
        corners = (
            np.asarray([[x, y, 1], [x, b, 1], [r, y, 1], [r, b, 1]], dtype=np.float32) @ matrix.T
        )
        if np.any(corners < 0) or np.any(corners > photo.size):
            raise AlignmentError("A reading area moved outside the photo.")
    return matrix


def center_shift(matrix: Transform, areas: tuple[Area, ...]) -> tuple[int, int]:
    """How far the middle of all areas moved."""
    x = (min(a.x for a in areas) + max(a.x + a.width for a in areas)) / 2
    y = (min(a.y for a in areas) + max(a.y + a.height for a in areas)) / 2
    moved = matrix @ (x, y, 1)
    return round(float(moved[0]) - x), round(float(moved[1]) - y)


def edge_room(matrix: Transform, areas: tuple[Area, ...], size: tuple[int, int]) -> float:
    """The smallest distance to the edge, as a share of the longer side of the photo."""
    boxes = [area.box() for area in areas]
    corners = np.array([(x, y, 1) for a, b, c, d in boxes for x in (a, c) for y in (b, d)])
    found = corners @ matrix.T
    return round(float(min(found.min(), (np.array(size) - found).min())) / max(size), 4)


def upright_turn(matrix: Transform, previous: int = 0) -> int:
    """Clockwise degrees that put the photo as upright as the reference.

    Measured angles vary a little, so nearly the same angle counts as the previous one.
    """
    turn = -degrees(atan2(matrix[1, 0], matrix[0, 0]))
    for steady in (previous, 0, 90, 180, -90):
        if abs((turn - steady + 180) % 360 - 180) < MIN_TURN:
            return steady
    return round(turn)


def turned(
    matrix: Transform, turn: int, before: tuple[int, int], after: tuple[int, int]
) -> Transform:
    """The transform into a photo that was turned around its center onto another canvas."""
    angle = radians(turn)
    rotation = np.array([[cos(angle), -sin(angle)], [sin(angle), cos(angle)]])
    result: Transform = rotation @ matrix
    result[:, 2] += np.array(after) / 2 - rotation @ (np.array(before) / 2)
    return result


def registered_photo(
    reference: Image.Image, photo: Image.Image, areas: tuple[Area, ...], *, force: bool = False
) -> Image.Image:
    """Map the current photo into reference coordinates using fixed face markings."""
    matrix = registration_transform(reference, photo, areas, force=force)
    return photo if matrix is None else warped(photo, matrix, reference.size)


def warped(photo: Image.Image, matrix: Transform, size: tuple[int, int]) -> Image.Image:
    return Image.fromarray(
        cv2.warpAffine(
            np.asarray(photo.convert("RGB")),
            matrix,
            size,
            flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
        )
    )
