"""Drawn round instruments with a scale and a needle."""

from dataclasses import dataclass, replace
from math import cos, radians, sin

from PIL import Image, ImageDraw, ImageFont

from . import photo
from .photo import FACE, MIDDLE, NORMAL, RADIUS, SUPERSAMPLE, WALL, Shot

NEEDLE_HEIGHT = 0.05 * RADIUS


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
    image, pen = canvas(WALL, "RGB")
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


def layers(gauge: Gauge, value: float | None) -> list[tuple[Image.Image, float]]:
    """Without a value the needle is missing."""
    found = [(draw_face(gauge), 0.0)]
    if value is not None:
        found.append((draw_needle(gauge, value), NEEDLE_HEIGHT))
    return found


def photograph(gauge: Gauge, value: float | None, shot: Shot = NORMAL) -> Image.Image:
    return photo.photograph(layers(gauge, value), shot)
