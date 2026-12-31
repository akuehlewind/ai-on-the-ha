"""Find the round outline of a meter around its reading areas."""

from collections.abc import Sequence
from math import hypot

import cv2
import numpy as np
from PIL import Image

from .alignment import Area

Box = tuple[int, int, int, int]

WORKING_SIZE = 480
# Share of the directions in which the rim has to be visible.
CLEAR_RIM = 0.55


def find_outline(image: Image.Image, areas: Sequence[Area]) -> Box | None:
    """Return left, top, width and height of the meter, or None without a clear round rim."""
    if not areas:
        return None
    scale = min(1.0, WORKING_SIZE / max(image.size))
    size = round(image.width * scale), round(image.height * scale)
    gray = np.asarray(image.convert("L").resize(size, Image.Resampling.BOX), dtype=np.float32)
    # Equal steps count the same in the light and in the dark part of a photo.
    gray = np.log(cv2.GaussianBlur(gray, (0, 0), 1.2) + 12)
    points = np.array(
        [
            (x * scale, y * scale)
            for a in areas
            for x in (a.x, a.x + a.width)
            for y in (a.y, a.y + a.height)
        ],
        dtype=np.float32,
    )
    (mid_x, mid_y), inner = cv2.minEnclosingCircle(points)
    outer = min(max(size) * 0.75, inner * 3.2)
    if outer - inner * 0.9 < 10:
        # No room around the areas, or areas too small to measure a rim.
        return None
    angles = np.radians(np.arange(0, 360, 4))
    cosine, sine = np.cos(angles), np.sin(angles)

    def rims(x: float, y: float, step: float) -> tuple[np.ndarray, np.ndarray]:
        """Return for each radius which share of the directions crosses an edge there."""
        radii = np.arange(inner * 0.9, outer, step)
        map_x = (x + radii[:, None] * cosine).astype(np.float32)
        map_y = (y + radii[:, None] * sine).astype(np.float32)
        rays = cv2.remap(gray, map_x, map_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        width = max(1, round(3 / step))
        change = np.abs(rays[2 * width :] - rays[: -2 * width])
        inside = (map_x >= 1) & (map_x < size[0] - 2) & (map_y >= 1) & (map_y < size[1] - 2)
        inside = inside[width:-width]
        edge = (change > 0.12) & inside
        return radii[width:-width], edge.mean(axis=1)

    def best(x: float, y: float, step: float) -> tuple[float, float]:
        radii, share = rims(x, y, step)
        reach = np.hypot(points[:, 0] - x, points[:, 1] - y).max()
        # Texture has edges at every radius. A rim stands out from the radii around it.
        share = np.where(radii >= reach, share - np.median(share), 0)
        at = int(share.argmax())
        return float(share[at]), float(radii[at])

    span = inner * 1.4
    found = (0.0, float(mid_x), float(mid_y), 0.0)
    for dx in np.linspace(-span, span, 15):
        for dy in np.linspace(-span, span, 15):
            if hypot(dx, dy) <= span:
                share, radius = best(mid_x + dx, mid_y + dy, 2)
                found = max(found, (share, float(mid_x + dx), float(mid_y + dy), radius))
    for step in (span / 14, span / 28, 1.0):
        _, x, y, _ = found
        for dx in (-step, 0, step):
            for dy in (-step, 0, step):
                share, radius = best(x + dx, y + dy, 1)
                found = max(found, (share, x + dx, y + dy, radius))
    share, x, y, radius = found
    if share < CLEAR_RIM:
        return None
    left, top = max(0, round((x - radius) / scale)), max(0, round((y - radius) / scale))
    right = min(image.width, round((x + radius) / scale))
    bottom = min(image.height, round((y + radius) / scale))
    return left, top, right - left, bottom - top
