"""Bring a later photo of a dial into the position of the reference photo."""

from typing import Any

import cv2
import numpy as np

from .needle import BINS, DISTANCES, Pixels, far
from .scale import Scale, turned

SIZE = 540
RADIUS = 200.0
CENTER = (SIZE / 2, SIZE / 2)
CLEAR_MATCH = 0.45

Matrix = np.typing.NDArray[np.float64]
Mask = np.typing.NDArray[np.bool_]


class FaceError(ValueError):
    pass


def to_dial(scale: Scale) -> Matrix:
    """Map the reference photo onto a square in which every dial has the same size."""
    factor = RADIUS / scale.radius
    return np.array(
        [
            [factor, 0, CENTER[0] - factor * scale.x],
            [0, factor, CENTER[1] - factor * scale.y],
            [0, 0, 1],
        ]
    )


def warp(image: Pixels, matrix: Matrix) -> Pixels:
    factor = float(np.sqrt(abs(np.linalg.det(matrix[:2, :2]))))
    if factor < 0.8:
        image = np.asarray(cv2.GaussianBlur(image, (0, 0), 0.4 / factor), dtype=np.float32)
    return np.asarray(
        cv2.warpPerspective(
            image, matrix, (SIZE, SIZE), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
        ),
        dtype=np.float32,
    )


def inside(matrix: Matrix, shape: tuple[int, ...]) -> Mask:
    """Return the part of the dial that the photo really shows."""
    full = np.full(shape[:2], 255, dtype=np.uint8)
    return np.asarray(cv2.warpPerspective(full, matrix, (SIZE, SIZE)) > 250)


def flat(image: Pixels) -> Pixels:
    """Remove brightness, color cast and slow changes of the light."""
    gray = image.mean(axis=2)
    mean = cv2.GaussianBlur(gray, (0, 0), 14)
    spread = np.sqrt(cv2.GaussianBlur((gray - mean) ** 2, (0, 0), 20))
    return np.asarray((gray - mean) / (spread + 0.04 * mean + 2), dtype=np.float32)


def print_mask(needle_angle: float) -> Mask:
    """Mark the printed dial without the needle, its short end and the center."""
    y, x = np.mgrid[:SIZE, :SIZE].astype(np.float64)
    x, y = x - CENTER[0], y - CENTER[1]
    distance = np.hypot(x, y) / RADIUS
    dx, dy = turned(needle_angle)
    along, across = x * dx + y * dy, np.abs(x * dy - y * dx)
    needle = (across < 0.09 * RADIUS) & (along > -0.6 * RADIUS)
    return np.asarray((distance > 0.3) & (distance < 1.25) & ~needle)


def likeness(first: Pixels, second: Pixels, mask: Mask) -> float:
    a, b = first[mask], second[mask]
    if a.size < 2000:
        return 0.0
    a, b = a - a.mean(), b - b.mean()
    return float((a * b).sum() / np.sqrt((a**2).sum() * (b**2).sum() + 1e-9))


def features(image: Pixels, mask: Mask | None) -> tuple[Pixels, Any]:
    shades = np.clip(128 + 45 * image, 0, 255).astype(np.uint8)
    detector = cv2.SIFT.create(nfeatures=900, contrastThreshold=0.02)
    area = None if mask is None else mask.astype(np.uint8) * 255
    points, description = detector.detectAndCompute(shades, area)
    return np.array([p.pt for p in points], dtype=np.float32), description


def allowed(matrix: Matrix) -> bool:
    """The camera is fixed. It can be bumped, but the dial stays about where it was."""
    center = matrix @ (*CENTER, 1)
    if center[2] <= 0:
        return False
    parts = matrix[:2, :2] / matrix[2, 2]
    size = float(np.sqrt(abs(np.linalg.det(parts))))
    turn = abs(float(np.degrees(np.arctan2(parts[1, 0], parts[0, 0]))))
    distance = float(np.hypot(center[0] / center[2] - CENTER[0], center[1] / center[2] - CENTER[1]))
    return 0.75 < size < 1.35 and turn < 30 and distance < 0.9 * RADIUS


def match(reference: Pixels, photo: Pixels, mask: Mask) -> Matrix | None:
    """Find where the features of the dial went. The result maps the photo onto the dial."""
    known, wanted = features(reference, mask)
    found, seen = features(photo, None)
    if wanted is None or seen is None or len(found) < 12 or len(known) < 12:
        return None
    pairs = [
        a for a, b in cv2.BFMatcher().knnMatch(wanted, seen, k=2) if a.distance < 0.75 * b.distance
    ]
    if len(pairs) < 10:
        return None
    target = np.array([known[p.queryIdx] for p in pairs])
    source = np.array([found[p.trainIdx] for p in pairs])
    matrix, hits = cv2.estimateAffine2D(source, target, ransacReprojThreshold=4)
    if matrix is None or hits.sum() < 8:
        return None
    return np.vstack((matrix, (0, 0, 1)))


def refine(reference: Pixels, photo: Pixels, start: Matrix, mask: Mask) -> Matrix:
    """Improve a position by comparing all pixels. Keep the start if that does not work."""
    # The library searches the mapping in the other direction.
    guess = np.linalg.inv(start).astype(np.float32)
    guess /= guess[2, 2]
    ending = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 40, 1e-5)
    try:
        _, found = cv2.findTransformECC(
            reference,
            photo,
            guess,
            cv2.MOTION_HOMOGRAPHY,
            ending,
            mask.astype(np.uint8) * 255,
            5,
        )
        return np.asarray(np.linalg.inv(found.astype(np.float64)))
    except (cv2.error, np.linalg.LinAlgError):
        return start


def print_turns(reference: Pixels, photo: Pixels, needle_angle: float) -> tuple[float, float]:
    """Compare the printed ring at every rotation.

    Marks repeat, so a photo could fit one mark further. Only the numbers tell the difference.
    """

    def ring(image: Pixels) -> Pixels:
        angles = np.radians(np.arange(BINS) * 360 / BINS)
        distance = RADIUS * DISTANCES[DISTANCES > 0.45]
        x = CENTER[0] + np.outer(np.sin(angles), distance)
        y = CENTER[1] - np.outer(np.cos(angles), distance)
        return np.asarray(
            cv2.remap(image, x.astype(np.float32), y.astype(np.float32), cv2.INTER_LINEAR)
        )

    first, second = ring(reference), ring(photo)
    keep = far(needle_angle, 7)
    first = np.where(keep[:, None], first - first[keep].mean(axis=0), 0)
    second = second - second.mean(axis=0)
    spectrum = np.fft.rfft(second, axis=0) * np.conj(np.fft.rfft(first, axis=0))
    together = np.fft.irfft(spectrum, n=BINS, axis=0).sum(axis=1)
    here = float(together[np.r_[-3:4]].max())
    elsewhere = float(together[far(0, 4)].max())
    return here, elsewhere


def align(
    reference: Pixels, photo: Pixels, scale: Scale, needle_angle: float
) -> tuple[Pixels, Pixels, Mask]:
    """Return both dials in the same position and the part that the photo shows."""
    base = to_dial(scale)
    known = warp(reference, base)
    print_only = print_mask(needle_angle) & inside(base, reference.shape)
    known_flat = flat(known)
    shown = warp(photo, base)
    candidates = [np.eye(3)]
    moved = match(known_flat, flat(shown), print_only)
    if moved is not None and allowed(moved):
        candidates.insert(0, moved)
    best: tuple[float, Matrix] | None = None
    for start in candidates:
        found = refine(known_flat, flat(shown), start, print_only)
        if not allowed(found):
            continue
        full = found @ base
        visible = inside(full, photo.shape)
        score = likeness(known_flat, flat(warp(photo, full)), print_only & visible)
        if best is None or score > best[0]:
            best = score, full
        if score > 0.8:
            break
    if best is None or best[0] < CLEAR_MATCH:
        raise FaceError("The dial could not be found in the photo.")
    full = best[1]
    result = warp(photo, full)
    here, elsewhere = print_turns(known_flat, flat(result), needle_angle)
    if elsewhere > 0.9 * here:
        raise FaceError("The position of the dial is not clear.")
    return known, result, inside(full, photo.shape)
