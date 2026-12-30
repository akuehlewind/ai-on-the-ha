"""A camera that photographs drawn instruments, in good and in bad conditions.

An instrument consists of layers. A needle sits above its dial, so a camera that looks from the
side sees it shifted, as on a real instrument.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from math import cos, radians, sin
from typing import Any

import cv2
import numpy as np
from numpy.typing import NDArray
from PIL import Image

FACE = 900
MIDDLE = FACE / 2
RADIUS = 380
FOCAL = 2200.0
SUPERSAMPLE = 2
WALL = (118, 124, 128)


@dataclass(frozen=True)
class Shot:
    """The view, the light and the faults of one photo."""

    width: int = 800
    height: int = 600
    fill: float = 0.86  # The part of the photo height that the dial takes up.
    shift: tuple[float, float] = (0, 0)
    turn: float = 0
    tilt: float = 0
    tilt_direction: float = 0
    light: float = 1
    tint: float = 0  # 1 is the blue cast of a dark photo.
    falloff: float = 0  # 1 leaves a quarter of the light at the edge.
    glare: float = 0
    glare_at: tuple[float, float] = (0.62, 0.36)
    blur: float = 0.6
    noise: float = 2
    quality: int = 85
    hidden: bool = False  # Something covers a part of the dial.
    seed: int = 0


def view(shot: Shot, height: float) -> NDArray[np.float64]:
    """Project a plane at the given height above the dial into the photo."""
    direction = radians(shot.tilt_direction)
    tilt = radians(shot.tilt)
    axis = np.array([cos(direction), sin(direction), 0.0]) * tilt
    turn, _ = cv2.Rodrigues(np.array([0.0, 0.0, radians(shot.turn)]))
    lean, _ = cv2.Rodrigues(axis)
    rotation = lean @ turn
    scale = shot.fill * shot.height / (2 * (RADIUS + 45))
    lens = np.array(
        [
            [FOCAL * scale, 0, shot.width / 2 + shot.shift[0]],
            [0, FOCAL * scale, shot.height / 2 + shot.shift[1]],
            [0, 0, 1],
        ]
    )
    plane = np.column_stack(
        (rotation[:, 0], rotation[:, 1], rotation @ (0, 0, -height) + (0, 0, FOCAL))
    )
    center = np.array([[1, 0, -MIDDLE], [0, 1, -MIDDLE], [0, 0, 1.0]])
    projection: NDArray[np.float64] = lens @ plane @ center
    return projection


def photograph(layers: Sequence[tuple[Image.Image, float]], shot: Shot = Shot()) -> Image.Image:
    """Take one photo of layers at their heights above the dial. The first one is opaque."""
    size = shot.width, shot.height
    (face, height), *raised = layers
    pixels: NDArray[Any] = cv2.warpPerspective(
        np.asarray(face, dtype=np.float32),
        view(shot, height),
        size,
        flags=cv2.INTER_AREA,
        borderValue=WALL,
    )
    for image, height in raised:
        part = np.asarray(image, dtype=np.float32)
        solid = part[..., 3:] / 255
        layer: NDArray[Any] = np.dstack((part[..., :3] * solid, solid))
        layer = cv2.warpPerspective(layer, view(shot, height), size, flags=cv2.INTER_AREA)
        pixels = pixels * (1 - layer[..., 3:]) + layer[..., :3]
    y, x = np.mgrid[: shot.height, : shot.width].astype(np.float32)
    if shot.hidden:
        pixels[(x + 0.4 * y) > 0.62 * shot.width] = (90, 80, 70)
    spread = 0.33 * shot.width
    distance = (x - shot.width / 2) ** 2 + (y - shot.height / 2) ** 2
    light = shot.light * (1 - 0.75 * shot.falloff * (1 - np.exp(-distance / 2 / spread**2)))
    tint = 1 - shot.tint * np.array([0.45, 0.25, 0.12])
    pixels = pixels * light[..., None] * tint
    if shot.glare:
        gx, gy = shot.glare_at[0] * shot.width, shot.glare_at[1] * shot.height
        spot = np.exp(-((x - gx) ** 2 + (y - gy) ** 2) / 2 / (0.05 * shot.width) ** 2)
        pixels += (320 * shot.glare * spot)[..., None]
    random = np.random.default_rng(shot.seed)
    pixels += shot.tint * (4 * np.sin(y * 2 * np.pi / 7))[..., None] * np.array([0.3, 0.6, 1])
    pixels = np.asarray(cv2.GaussianBlur(pixels, (0, 0), max(0.1, shot.blur)), dtype=np.float64)
    pixels += random.normal(0, max(0.01, shot.noise), pixels.shape)
    photo = np.clip(pixels, 0, 255).astype(np.uint8)
    _, data = cv2.imencode(".jpg", photo[..., ::-1], [cv2.IMWRITE_JPEG_QUALITY, shot.quality])
    seen = np.asarray(cv2.imdecode(data, cv2.IMREAD_COLOR))
    return Image.fromarray(seen[..., ::-1])


NORMAL = Shot()
CONDITIONS = {
    "clear": NORMAL,
    "dark and blue": Shot(light=0.35, tint=1, falloff=0.6, noise=4, quality=70),
    "uneven light": Shot(falloff=1, noise=3),
    "lamp reflection": Shot(glare=1, falloff=0.4),
    "blurred": Shot(blur=2.6, noise=3),
    "noise and compression": Shot(noise=11, quality=35),
    "small dial": Shot(fill=0.5, blur=0.9, noise=4, quality=70),
    "seen from the side": Shot(tilt=16, tilt_direction=60),
}
# These photos may be refused, but must not give a wrong value.
HARSH = {
    "very dark": Shot(light=0.1, tint=1, falloff=1, noise=5, quality=60),
    "very blurred": Shot(blur=6, noise=4),
    "reflection on the needle": Shot(glare=1.6, glare_at=(0.5, 0.42), falloff=0.5),
    "steep view": Shot(tilt=30, tilt_direction=20),
    "covered": Shot(hidden=True),
    "cut off": Shot(shift=(330, 60)),
    "bright": Shot(light=1.7),
}


def moved(shot: Shot, seed: int, amount: float = 1) -> Shot:
    """The same camera later: a slightly different position and other noise."""
    random = np.random.default_rng(1000 + seed)
    dx, dy, turn = random.uniform(-1, 1, 3) * amount
    return replace(
        shot,
        shift=(shot.shift[0] + 5 * dx, shot.shift[1] + 5 * dy),
        turn=shot.turn + 1.2 * turn,
        light=shot.light * (1 + 0.15 * dx),
        seed=seed,
    )
