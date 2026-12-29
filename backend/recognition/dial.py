"""Conservative reader for a red pointer on a white circular dial."""

from math import atan2, cos, degrees, hypot, radians, sin
from typing import cast

import cv2
import numpy as np
from PIL import Image


def _dark_pointer(rgb: Image.Image) -> int | None:
    """A dark needle must stand out at three radii in the same direction."""
    gray = rgb.convert("L")
    cx, cy = (gray.width - 1) / 2, (gray.height - 1) / 2
    directions = []
    for radius in (0.53, 0.62, 0.70):
        ring = [
            cast(
                int,
                gray.getpixel(
                    (
                        round(cx + cx * radius * sin(radians(a))),
                        round(cy - cy * radius * cos(radians(a))),
                    )
                ),
            )
            for a in range(360)
        ]
        scores = [sum(ring[(a + d) % 360] for d in range(-4, 5)) / 9 for a in range(360)]
        direction = scores.index(min(scores))
        other = min(scores[(direction + d) % 360] for d in range(28, 333))
        if sorted(scores)[180] - scores[direction] < 24 or other - scores[direction] < 12:
            return None
        floor = sorted(scores)[180]
        weights = [max(0.0, floor - v - (floor - scores[direction]) * 0.48) for v in scores]
        sx = sum(w * sin(radians(a)) for a, w in enumerate(weights))
        sy = sum(w * cos(radians(a)) for a, w in enumerate(weights))
        if hypot(sx, sy) < 0.87 * sum(weights):
            return None
        directions.append(round(degrees(atan2(sx, sy))) % 360)
    offsets = [(a - directions[0] + 180) % 360 - 180 for a in directions]
    if max(offsets) - min(offsets) > 10:
        return None
    return round(directions[0] + sum(offsets) / 3) % 360


def _hub_direction(image: Image.Image, *, verify_center: bool = False) -> int | None:
    """Locate a solid dark hub and measure the direction of its connected needle."""
    gray = np.asarray(image.convert("L").resize((96, 96), Image.Resampling.BILINEAR))
    y, x = np.ogrid[:96, :96]
    disk = (x - 47.5) ** 2 + (y - 47.5) ** 2 < 38**2
    low, high = np.percentile(gray[disk], (12, 72))
    if high - low < 10:
        return None
    ink = ((gray < (low + high) / 2) & disk).astype(np.uint8)
    return _needle_direction(ink, verify_center)


def _red_direction(image: Image.Image) -> int | None:
    """Measure a red needle with its hub. Printed numbers do not count, whatever they touch."""
    small = image.resize((96, 96), Image.Resampling.BILINEAR)
    red, green, blue = np.moveaxis(np.asarray(small).astype(float), 2, 0)
    ink = (red >= 60) & (red >= green * 1.42) & (red >= blue * 1.32)
    return _needle_direction(ink.astype(np.uint8), verify_center=True)


def _needle_direction(ink: np.ndarray, verify_center: bool) -> int | None:
    y, x = np.ogrid[:96, :96]
    distance = cv2.distanceTransform(ink, cv2.DIST_L2, 5)
    distance[(x - 47.5) ** 2 + (y - 47.5) ** 2 > 12**2] = 0
    cy, cx = np.unravel_index(distance.argmax(), distance.shape)
    radius = distance[cy, cx]
    if not 5 <= radius <= 23:
        return None
    if verify_center and hypot(cx - 47.5, cy - 47.5) > max(6, 0.65 * radius):
        return None
    _, labels = cv2.connectedComponents(ink)
    yy, xx = np.where(labels == labels[cy, cx])
    dx, dy = xx - cx, cy - yy
    length = np.hypot(dx, dy)
    tip = length > max(1.35 * radius, np.percentile(length, 86))
    if tip.sum() < 12 or length.max() < 1.65 * radius:
        return None
    vx, vy = dx[tip].sum(), dy[tip].sum()
    if np.hypot(vx, vy) < 0.94 * length[tip].sum():
        return None
    if verify_center:
        # A letter can have a dominant stroke, but the outer needle must form
        # a narrow shaft pointing away from the hub along that same direction.
        norm = hypot(vx, vy)
        along = (dx * vx + dy * vy) / norm
        across = (dx * vy - dy * vx) / norm
        shaft = across[np.abs(along - 0.8 * along.max()) < 2]
        if along.max() < 24 or shaft.size < 2 or np.ptp(shaft) > 0.35 * along.max():
            return None
    return round(degrees(atan2(vx, vy))) % 360


def pointer_angle(image: Image.Image) -> int | None:
    """Measure a unique pointer direction clockwise from twelve o’clock."""
    if image.width < 24 or image.height < 24:
        return None
    rgb = image.convert("RGB")
    rgb.thumbnail((320, 320), Image.Resampling.LANCZOS)
    pixels = rgb.load()
    if pixels is None:
        return None
    width, height = rgb.size
    cx, cy = (width - 1) / 2, (height - 1) / 2
    radius = min(width, height) * 0.48
    if radius <= 0 or max(width, height) / min(width, height) > 1.5:
        return None

    # Accumulate needle evidence by angle. Exclude the hub and outer rim.
    bins = [0] * 360
    for y in range(height):
        for x in range(width):
            dx, dy = x - cx, y - cy
            r = hypot(dx, dy) / radius
            if not 0.12 <= r <= 0.48:
                continue
            pixel = pixels[x, y]
            if not isinstance(pixel, tuple) or len(pixel) < 3:
                continue
            red, green, blue = pixel[:3]
            if red >= 135 and red >= green * 1.42 and red >= blue * 1.32:
                angle = int(round(degrees(atan2(dx, -dy)))) % 360
                bins[angle] += 1

    # Smooth nearby pixels so diagonal rasterization and JPEG artifacts do not
    # split a thin needle across adjacent bins.
    scores = [sum(bins[(i + offset) % 360] for offset in range(-3, 4)) for i in range(360)]
    peak = max(scores)
    if peak < max(7, int(radius * 0.11)):
        dark_angle = _hub_direction(rgb)
        if dark_angle is None:
            dark_angle = _dark_pointer(rgb)
        if dark_angle is None:
            return None
        peak_angle = dark_angle
    elif (red_angle := _red_direction(rgb)) is not None:
        # A wide hub covers the inner ring in every direction. The whole needle is clearer.
        peak_angle = red_angle
    else:
        peak_angle = scores.index(peak)
        runner_up = max(scores[(peak_angle + offset) % 360] for offset in range(12, 349))
        if runner_up >= peak * 0.70:
            return None

    return peak_angle


def dial_digit(
    angle: int, zero_degrees: int, clockwise: bool, finer_phase: int | None = None
) -> int:
    phase = ((angle - zero_degrees) * (1 if clockwise else -1)) % 360
    if finer_phase is not None:
        # The finer dial tells how far this pointer is between two digits. Pointers often
        # sit a few degrees off, so take the digit that fits this position best.
        return round((phase - finer_phase / 10) / 36) % 10
    tick = round(phase / 36)
    if abs(phase - tick * 36) <= 4:
        return tick % 10
    return phase // 36


def read_dial(image: Image.Image, zero_degrees: int, clockwise: bool) -> int | None:
    if type(zero_degrees) is not int or not isinstance(clockwise, bool):
        return None
    angle = pointer_angle(image)
    return dial_digit(angle, zero_degrees, clockwise) if angle is not None else None


def dial_proposals(image: Image.Image) -> list[tuple[int, int, int, int, int]]:
    """Suggest (left, top, right, bottom, needle degrees) in input image coordinates."""
    scale = min(1.0, 640 / max(image.size))
    gray = cv2.resize(
        np.asarray(image.convert("L")),
        (max(1, round(image.width * scale)), max(1, round(image.height * scale))),
    )
    if min(gray.shape) < 30:
        return []
    candidates: list[tuple[int, int, int, int, int]] = []
    # Local contrast affects the edge votes for faint, printed dial rims.
    # Keep the first pass's verified geometry and give weaker rims a second
    # chance under slightly less aggressive contrast enhancement.
    for contrast_limit in (3, 2):
        contrast = cv2.createCLAHE(clipLimit=contrast_limit).apply(gray)
        circles = cv2.HoughCircles(
            cv2.GaussianBlur(contrast, (5, 5), 0),
            cv2.HOUGH_GRADIENT,
            1,
            25,
            param1=55,
            param2=30,
            minRadius=15,
            maxRadius=65,
        )
        if circles is None:
            continue
        for x, y, r in np.rint(circles[0]).astype(int):
            box = (
                round((x - r) / scale),
                round((y - r) / scale),
                round((x + r) / scale),
                round((y + r) / scale),
            )
            if box[0] < 0 or box[1] < 0 or box[2] > image.width or box[3] > image.height:
                continue
            if any(
                hypot(x / scale - (left + right) / 2, y / scale - (top + bottom) / 2)
                < min(r / scale, (right - left) / 2)
                for left, top, right, bottom, _ in candidates
            ):
                continue
            angle = _hub_direction(image.crop(box), verify_center=True)
            if angle is not None:
                candidates.append((*box, angle))
    return candidates
