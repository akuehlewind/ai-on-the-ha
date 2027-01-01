"""Drawn water, gas and electricity meters that count up."""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from math import cos, radians, sin

from PIL import Image, ImageDraw, ImageFont

from . import photo
from .photo import FACE, MIDDLE, NORMAL, SUPERSAMPLE, WALL, Shot

INK = (28, 30, 32)
PAPER = (226, 229, 224)
RED = (176, 34, 38)
Color = tuple[int, int, int]


@dataclass(frozen=True)
class Meter:
    unit: str
    wheels: int
    red: int = 0  # Wheels behind the decimal point.
    dials: int = 0  # Dials for the decimal places after the wheels.
    round: bool = False
    label: str = ""
    dark: bool = False  # Light digits on black wheels. The last one turns steadily past a scale.

    @property
    def places(self) -> int:
        """The decimal places that can be read."""
        return self.red + self.dials

    @property
    def capacity(self) -> Decimal:
        return Decimal(10) ** self.wheels

    def shown(self, value: Decimal) -> str:
        """The digits of all wheels and dials, without the decimal point."""
        steps = int(value % self.capacity * 10**self.places)
        return f"{steps:0{self.wheels + self.places}d}"


class Pen:
    """Draw on a finer grid, so that the reduced picture has smooth edges."""

    def __init__(self) -> None:
        self.image = Image.new("RGB", (FACE * SUPERSAMPLE,) * 2, WALL)
        self.pen = ImageDraw.Draw(self.image)

    def box(
        self, x: float, y: float, width: float, height: float, fill: Color, corner: float = 0
    ) -> None:
        """Draw a rectangle around its center."""
        edges = x - width / 2, y - height / 2, x + width / 2, y + height / 2
        box = tuple(edge * SUPERSAMPLE for edge in edges)
        self.pen.rounded_rectangle(box, corner * SUPERSAMPLE, fill=fill)

    def disc(self, x: float, y: float, radius: float, fill: Color, edge: int = 0) -> None:
        box = tuple(v * SUPERSAMPLE for v in (x - radius, y - radius, x + radius, y + radius))
        self.pen.ellipse(box, fill=fill, outline=INK, width=edge * SUPERSAMPLE)

    def shape(self, points: Sequence[tuple[float, float]], fill: Color) -> None:
        self.pen.polygon([(x * SUPERSAMPLE, y * SUPERSAMPLE) for x, y in points], fill=fill)

    def text(self, x: float, y: float, text: str, size: int, fill: Color = INK) -> None:
        font = ImageFont.load_default(size=size * SUPERSAMPLE)
        self.pen.text((x * SUPERSAMPLE, y * SUPERSAMPLE), text, font=font, fill=fill, anchor="mm")

    def unit(self, x: float, y: float, unit: str, size: int) -> None:
        """The font has no superscript, so the exponent is a smaller digit."""
        base = unit.rstrip("³")
        self.text(x, y, base, size)
        if base != unit:
            self.text(x + 0.62 * size, y - 0.3 * size, "3", round(0.6 * size))

    def finish(self) -> Image.Image:
        return self.image.resize((FACE, FACE), Image.Resampling.LANCZOS)


WHEEL = 58, 84, 74  # Width, height and distance of the windows.


def draw_wheels(
    pen: Pen, digits: str, red: int, y: float, rolling: bool, unit: str, carry: float = 0
) -> None:
    width, height, step = WHEEL
    gap = 18 if red else 0  # Room for the decimal point.
    left = MIDDLE - (step * (len(digits) - 1) + gap) / 2
    for i, digit in enumerate(digits):
        x = left + step * i
        behind = i >= len(digits) - red
        if behind:
            x += gap
        if red and i == len(digits) - red:
            pen.disc(x - (step + gap) / 2, y + height / 2 - 4, 6, INK)
        paper, ink = (RED, (245, 240, 236)) if behind else (PAPER, INK)
        # A strip with this digit and the next one is seen through the window.
        window = Image.new("RGB", (width * SUPERSAMPLE, height * SUPERSAMPLE), paper)
        shift = 0.5 if rolling and i == len(digits) - 1 else 0.0
        # A wheel moves together with the last one when all wheels between them go from 9 to 0.
        if not digits[i + 1 :].strip("9"):
            shift = max(shift, carry)
        font = ImageFont.load_default(size=62 * SUPERSAMPLE)
        for row, shown in enumerate((digit, str((int(digit) + 1) % 10))):
            middle = width * SUPERSAMPLE / 2, height * SUPERSAMPLE * (0.5 + row - shift)
            ImageDraw.Draw(window).text(middle, shown, font=font, fill=ink, anchor="mm")
        pen.box(x, y, width + 8, height + 8, (60, 62, 66))
        pen.image.paste(
            window, (round((x - width / 2) * SUPERSAMPLE), round((y - height / 2) * SUPERSAMPLE))
        )
    pen.unit(left + step * len(digits) + gap + 2, y + 18, unit, 34)


def draw_dark_wheels(pen: Pen, digits: str, red: int, y: float, phase: float) -> None:
    """Draw a black register. `phase` is how far the last wheel is on the way to the next digit."""
    light, black = (214, 222, 224), (22, 23, 26)
    width, height, step = WHEEL
    size = 72
    left = MIDDLE - step * (len(digits) - 1) / 2 - 20
    pen.box(MIDDLE, y, step * len(digits) + 110, height + 26, black)
    first_red = left + step * (len(digits) - red)
    pen.box(first_red + step * (red - 1) / 2 + 8, y, step * red + 16, height + 26, RED)
    pen.disc(first_red - step / 2 - 4, y + 32, 5, light)
    # A wheel moves together with the last one when all wheels between them go from 9 to 0.
    carry = max(0.0, (phase - 0.5) * 2)
    for i, digit in enumerate(digits):
        last = i == len(digits) - 1
        x = left + step * i + 16 * last
        wide = width + 20 if last else width - 6
        window = Image.new("RGB", (wide * SUPERSAMPLE, height * SUPERSAMPLE), black)
        drawing = ImageDraw.Draw(window)
        shift = phase if last else carry if not digits[i + 1 :].strip("9") else 0.0
        font = ImageFont.load_default(size=size * SUPERSAMPLE)
        pitch = 0.9 * height
        for row in (-1, 0, 1, 2):
            middle = wide * SUPERSAMPLE / 2, (height / 2 + (row - shift) * pitch) * SUPERSAMPLE
            shown = str((int(digit) + row) % 10)
            drawing.text(middle, shown, font=font, fill=light, anchor="mm")
            for mark in range(5 if last else 0):
                level = round(middle[1] + mark * pitch / 5 * SUPERSAMPLE)
                for start in (0, wide - 12):
                    edge = start * SUPERSAMPLE, level - 2, (start + 12) * SUPERSAMPLE, level + 2
                    drawing.rectangle(edge, fill=light)
        pen.image.paste(
            window, (round((x - wide / 2) * SUPERSAMPLE), round((y - height / 2) * SUPERSAMPLE))
        )
    for side in (-1, 1):
        pen.box(left + step * (len(digits) - 1) + 16 + side * 46, y, 10, 5, light)


def draw_sticker(pen: Pen, x: float, y: float) -> None:
    """Draw the label of a supplier with a barcode, which resembles a row of ones."""
    pen.box(x, y, 300, 150, (206, 208, 206))
    edge = x - 115.0
    for i, bar in enumerate("3121132311213211231123121"):
        if i % 2 == 0:
            pen.box(edge + int(bar) * 2.4, y - 20, int(bar) * 4.8, 70, INK)
        edge += int(bar) * 4.8
    pen.text(x, y + 42, "8051", 40)


def draw_dial(pen: Pen, x: float, y: float, place: int, phase: float) -> None:
    pen.disc(x, y, 72, (238, 240, 236), 3)
    for digit in range(10):
        angle = radians(36 * digit)
        pen.text(x + 52 * sin(angle), y - 52 * cos(angle), str(digit), 21)
    angle = radians(36 * phase)
    side = 11 * cos(angle), 11 * sin(angle)
    tip = x + 60 * sin(angle), y - 60 * cos(angle)
    pen.shape(((x - side[0], y - side[1]), tip, (x + side[0], y + side[1])), RED)
    pen.disc(x, y, 14, RED)
    pen.text(x, y - 88, f"x{Decimal(1).scaleb(-place):f}", 22)


DIAL_PLACES = ((640, 470), (560, 620), (400, 660), (265, 560))


def draw(
    meter: Meter, value: Decimal, rolling: bool = False, carry: float | None = None
) -> Image.Image:
    """Draw the front. `carry` is how far the wheels have already moved to the next number.

    By default, they move while the first dial goes from 9 to 0, as on a real meter.
    """
    if carry is None:
        carry = max(0.0, float(value % 1) * 10 - 9) if meter.dials else 0.0
    pen = Pen()
    if meter.round:
        pen.disc(MIDDLE, MIDDLE, 425, (74, 96, 128))
        pen.disc(MIDDLE, MIDDLE, 388, PAPER, 4)
    else:
        pen.box(MIDDLE, MIDDLE, 820, 720, (74, 78, 84), 30)
        pen.box(MIDDLE, MIDDLE, 768, 668, PAPER, 18)
    digits = meter.shown(value)
    front = digits[: meter.wheels + meter.red]
    y = 290 if meter.round else 330
    if meter.dark:
        past = float(value * 10**meter.places % 1)
        draw_dark_wheels(pen, front, meter.red, 560, 0.5 if rolling else past)
        draw_sticker(pen, 620, 380)
    else:
        draw_wheels(pen, front, meter.red, y, rolling, meter.unit, carry)
    pen.text(MIDDLE, y - 105, meter.label, 28)
    exact = value % 1 * 10**meter.red
    for place in range(1, meter.dials + 1):
        phase = float(exact * 10**place % 10)
        draw_dial(pen, *DIAL_PLACES[place - 1], meter.red + place, phase)
    return pen.finish()


METERS = {
    "water-dials": Meter("m³", 5, dials=4, round=True, label="Q3 4  R160"),
    "water-wheels": Meter("m³", 5, red=3, round=True, label="Q3 4  R160"),
    "gas-wheels": Meter("m³", 5, red=3, label="G4  Qmax 6 m³/h"),
    "gas-dark": Meter("m³", 5, red=3, label="G6  pmax 0.1 bar", dark=True),
    "energy-wheels": Meter("kWh", 6, red=1, label="230 V  10(60) A"),
    "hours": Meter("h", 6, red=1, label="HOURS"),
}


def photograph(
    meter: Meter,
    value: Decimal,
    shot: Shot = NORMAL,
    rolling: bool = False,
    carry: float | None = None,
) -> Image.Image:
    return photo.photograph([(draw(meter, value, rolling, carry), 0.0)], shot)
