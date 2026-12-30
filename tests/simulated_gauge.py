"""A camera that photographs drawn gauges, in good and in bad conditions.

The dial and the needle are drawn separately. The needle sits above the dial, so a camera that
looks from the side sees it shifted, as on a real instrument.
"""

from dataclasses import dataclass, replace
from math import cos, radians, sin

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

FACE = 900
MIDDLE = FACE / 2
RADIUS = 380
NEEDLE_HEIGHT = 0.05 * RADIUS
FOCAL = 2200.0
SUPERSAMPLE = 2


@dataclass(frozen=True)
class Gauge:
    low: float = 0
    high: float = 10
    step: float = 2
    unit: str = "bar"
    start: float = -135  # Clockwise from the top, like all angles here.
    sweep: float = 270
    minor: int = 5
    curve: float = 1  # Below 1, the marks at the beginning are further apart.
    needle: str = "plain"
    dark: bool = False
    second: tuple[float, str] | None = None  # The end and unit of a second, inner scale.
    pivot: tuple[float, float] = (0, 0)
    maker: str = "EN 837-1  CL 1.6"

    def angle(self, value: float) -> float:
        return self.start + self.sweep * self.share(value)

    def share(self, value: float) -> float:
        part = (value - self.low) / (self.high - self.low)
        return part if part <= 0 else part**self.curve

    def marks(self) -> list[float]:
        count = round((self.high - self.low) / self.step)
        return [self.low + self.step * i for i in range(count + 1)]


PRESSURE = Gauge()
GAUGES = {
    "pressure 0-10 bar": PRESSURE,
    "pressure 0-360 bar": Gauge(high=360, step=40, minor=4, needle="thin"),
    "vacuum": Gauge(low=-1, high=0, step=0.2, needle="counterweight"),
    "thermometer": Gauge(low=-20, high=60, step=10, unit="°C", minor=5, needle="red"),
    "thermometer 0-120": Gauge(high=120, step=20, unit="°C", minor=4, needle="wide"),
    "two scales": Gauge(high=16, step=4, minor=4, second=(232, "psi")),
    "dark dial": Gauge(high=6, step=1, dark=True, needle="plain"),
    "ring needle": Gauge(high=300, step=50, unit="mbar", needle="ring"),
    "ammeter": Gauge(
        high=60, step=10, unit="A", start=-50, sweep=100, minor=2, pivot=(0, 150), needle="thin"
    ),
    "uneven scale": Gauge(high=100, step=20, unit="A", curve=0.7, minor=2),
}


def point(gauge: Gauge, angle: float, distance: float) -> tuple[float, float]:
    x, y = (MIDDLE + RADIUS * p / 380 for p in gauge.pivot)
    return x + distance * sin(radians(angle)), y - distance * cos(radians(angle))


def ink(gauge: Gauge) -> tuple[int, int, int]:
    return (235, 235, 230) if gauge.dark else (22, 24, 26)


def canvas(color: tuple[int, ...], mode: str) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    image = Image.new(mode, (FACE * SUPERSAMPLE,) * 2, color)
    return image, ImageDraw.Draw(image)


def scaled(*points: tuple[float, float]) -> list[tuple[float, float]]:
    return [(x * SUPERSAMPLE, y * SUPERSAMPLE) for x, y in points]


def draw_face(gauge: Gauge) -> Image.Image:
    image, pen = canvas((118, 124, 128), "RGB")
    ground = (38, 40, 44) if gauge.dark else (236, 238, 234)
    for distance, color in ((RADIUS + 45, (70, 72, 76)), (RADIUS + 14, ground)):
        box = scaled((MIDDLE - distance,) * 2, (MIDDLE + distance,) * 2)
        pen.ellipse((*box[0], *box[1]), fill=color)
    reach = RADIUS - 12 if gauge.pivot == (0, 0) else RADIUS + 20
    color = ink(gauge)
    marks = gauge.marks()
    size = 46 if max(len(f"{v:g}") for v in marks) < 4 else 40
    font = ImageFont.load_default(size=size * SUPERSAMPLE)
    for low, high in zip(marks, marks[1:], strict=False):
        for i in range(gauge.minor + 1):
            angle = gauge.angle(low + (high - low) * i / gauge.minor)
            major = i in (0, gauge.minor)
            ends = point(gauge, angle, reach), point(gauge, angle, reach - (44 if major else 24))
            pen.line(scaled(*ends), fill=color, width=(8 if major else 3) * SUPERSAMPLE)
    for value in marks:
        place = scaled(point(gauge, gauge.angle(value), reach - 88))[0]
        pen.text(place, f"{value:g}", font=font, fill=color, anchor="mm")
    small = ImageFont.load_default(size=26 * SUPERSAMPLE)
    if gauge.second:
        end, unit = gauge.second
        for i in range(5):
            place = scaled(point(gauge, gauge.start + gauge.sweep * i / 4, reach - 165))[0]
            pen.text(place, f"{end * i / 4:g}", font=small, fill=(170, 40, 40), anchor="mm")
        pen.text(
            scaled((MIDDLE, MIDDLE - 95))[0], unit, font=small, fill=(170, 40, 40), anchor="mm"
        )
    below = MIDDLE + 150 if gauge.pivot == (0, 0) else MIDDLE - 40
    font = ImageFont.load_default(size=52 * SUPERSAMPLE)
    pen.text(scaled((MIDDLE, below))[0], gauge.unit, font=font, fill=color, anchor="mm")
    pen.text(scaled((MIDDLE, below + 60))[0], gauge.maker, font=small, fill=color, anchor="mm")
    return image.resize((FACE, FACE), Image.Resampling.LANCZOS)


def draw_needle(gauge: Gauge, value: float) -> Image.Image:
    image, pen = canvas((0, 0, 0, 0), "RGBA")
    angle = gauge.angle(value)
    color = (190, 32, 36) if gauge.needle == "red" else ink(gauge)
    half, tail, hub = {
        "thin": (4, 60, 20),
        "wide": (17, 70, 38),
        "counterweight": (10, 150, 30),
    }.get(gauge.needle, (10, 80, 30))
    tip = RADIUS - 48 if gauge.pivot == (0, 0) else RADIUS - 10
    center = point(gauge, angle, 0)
    sides = [point(replace(gauge, pivot=(0, 0)), angle + turn, half) for turn in (90, -90)]
    sides = [(x - MIDDLE + center[0], y - MIDDLE + center[1]) for x, y in sides]
    shape = [sides[0], point(gauge, angle, tip), sides[1], point(gauge, angle + 180, tail)]
    pen.polygon(scaled(*shape), fill=color)
    if gauge.needle == "counterweight":
        x, y = point(gauge, angle + 180, tail)
        pen.ellipse(tuple(sum(scaled((x - 34, y - 34), (x + 34, y + 34)), ())), fill=color)
    if gauge.needle == "ring":
        x, y = point(gauge, angle, 150)
        box = tuple(sum(scaled((x - 26, y - 26), (x + 26, y + 26)), ()))
        pen.ellipse(box, outline=color, width=9 * SUPERSAMPLE)
    x, y = center
    pen.ellipse(tuple(sum(scaled((x - hub, y - hub), (x + hub, y + hub)), ())), fill=color)
    return image.resize((FACE, FACE), Image.Resampling.LANCZOS)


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


def view(shot: Shot, height: float) -> np.ndarray:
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
    return lens @ plane @ center


def photograph(gauge: Gauge, value: float | None, shot: Shot = Shot()) -> Image.Image:
    """Take one photo. Without a value the needle is missing."""
    size = shot.width, shot.height
    face = np.asarray(draw_face(gauge), dtype=np.float32)
    pixels = cv2.warpPerspective(
        face, view(shot, 0), size, flags=cv2.INTER_AREA, borderValue=(118, 124, 128)
    )
    if value is not None:
        needle = np.asarray(draw_needle(gauge, value), dtype=np.float32)
        solid = needle[..., 3:] / 255
        layer = np.dstack((needle[..., :3] * solid, solid))
        layer = cv2.warpPerspective(layer, view(shot, NEEDLE_HEIGHT), size, flags=cv2.INTER_AREA)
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
    pixels = cv2.GaussianBlur(pixels, (0, 0), max(0.1, shot.blur))
    pixels += random.normal(0, max(0.01, shot.noise), pixels.shape)
    photo = np.clip(pixels, 0, 255).astype(np.uint8)
    _, data = cv2.imencode(".jpg", photo[..., ::-1], [cv2.IMWRITE_JPEG_QUALITY, shot.quality])
    return Image.fromarray(cv2.imdecode(data, cv2.IMREAD_COLOR)[..., ::-1])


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
