"""Read meters whose wheels lie in deep windows, with wide needles on dials without a rim."""

from datetime import UTC, datetime
from math import cos, radians, sin

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from backend.app.imaging import orient
from backend.recognition.analysis import Frame, analyze, whole_digit
from backend.recognition.dial import _red_direction, pointer_angle
from backend.recognition.glyphs import _SHORT_STEM_4, _WHEEL_STROKES, _bridged, match_digit
from backend.recognition.hidden import on_dark_wheel
from backend.recognition.layout import detect_orientation, flatten
from backend.recognition.proposals import _Cell, _even, suggest_regions
from backend.recognition.scales import find_numbered_dials

READING = "03584"
FRACTION = "2695"
INK, PAPER, SHADOW = (22, 22, 24), (196, 198, 196), (92, 94, 94)
DIALS = ((1010, 560), (880, 770), (660, 860), (430, 750))


def window(digit: int, band: float | None = None, marks: bool = True) -> Image.Image:
    """Draw a wheel in a deep window: its left side lies in the shadow and touches the digit."""
    image = Image.new("RGB", (76, 112), PAPER)
    pen = ImageDraw.Draw(image)
    lines = _SHORT_STEM_4 if digit == 4 else _WHEEL_STROKES[digit]
    for line in lines:
        points = [(17 + 5.6 * x, 21 + 7 * y) for x, y in line]
        pen.line(points, fill=INK, width=13, joint="curve")
        for x, y in (points[0], points[-1]):
            pen.ellipse((x - 6, y - 6, x + 6, y + 6), fill=INK)
    pen.rectangle((0, 0, 9, 111), fill=SHADOW)
    pen.rectangle((0, 0, 75, 4), fill=SHADOW)
    if marks:
        for top in (4, 44, 86):
            pen.rectangle((66, top, 75, top + 20), fill=INK)
    if band is not None:
        # The lamp is reflected by the glass in front of the wheel.
        pen.rectangle((8, 112 * band, 64, 112 * band + 4), fill=(140, 142, 140))
    return image


def needle(pen: ImageDraw.ImageDraw, x: float, y: float, angle: float) -> None:
    """Draw a wide needle without a round hub. Its blunt end is as heavy as its tip."""
    along = sin(radians(angle)), -cos(radians(angle))
    shape = ((92, 0), (20, 27), (-44, 31), (-44, -31), (20, -27))
    points = [(x + a * along[0] - b * along[1], y + a * along[1] + b * along[0]) for a, b in shape]
    pen.polygon(points, fill=(168, 24, 30))


def flow_wheel(image: Image.Image, x: float, y: float, turn: float) -> None:
    """Draw the silver wheel that shows a flow. Its red triangle is no needle."""
    pen = ImageDraw.Draw(image)
    for tooth in range(20):
        a = radians(18 * tooth + turn)
        ends = [(x + r * sin(a), y - r * cos(a)) for r in (70, 104)]
        pen.line(ends, fill=(238, 240, 242), width=14)
        ends = [(x + r * sin(a + 0.16), y - r * cos(a + 0.16)) for r in (70, 104)]
        pen.line(ends, fill=(120, 92, 88), width=12)
    pen.ellipse(
        (x - 72, y - 72, x + 72, y + 72), fill=(150, 158, 160), outline=(70, 74, 76), width=4
    )
    corners = [radians(turn + 120 * i) for i in range(3)]
    pen.polygon([(x + 58 * sin(a), y - 58 * cos(a)) for a in corners], fill=(168, 24, 30))


def meter(fraction: str = FRACTION, flow: float | None = None) -> Image.Image:
    image = Image.new("RGB", (1400, 1200), (48, 48, 52))
    pen = ImageDraw.Draw(image)
    pen.ellipse((180, 60, 1230, 1110), fill=PAPER, outline=(120, 120, 120), width=8)
    # Every second character of this mark is as evenly spaced as the wheels.
    large = ImageFont.load_default(size=54)
    for i, character in enumerate("M210301"):
        tile = Image.new("L", (60, 60))
        ImageDraw.Draw(tile).text((30, 30), character, font=large, fill=255, anchor="mm")
        image.paste(INK, (620 + 30 * i + 6 * (i > 2), 160), tile.resize((42, 60)))
    print_font = ImageFont.load_default(size=40)
    pen.text((700, 262), "AB-CD002-34671", font=print_font, fill=INK, anchor="mm", stroke_width=1)
    pen.rectangle((395, 312, 1005, 468), fill=(178, 180, 178), outline=(130, 130, 130), width=4)
    for i, digit in enumerate(READING):
        band = 0.66 if i == 0 else None
        image.paste(window(int(digit), band, marks=i < 4), (430 + 116 * i, 334))
    small = ImageFont.load_default(size=30)
    for place, (x, y) in enumerate(DIALS):
        turned = int(fraction[place:].ljust(4, "0")) / 1000
        for digit in range(10):
            a = radians(36 * digit)
            spot = x + 73 * sin(a), y - 73 * cos(a)
            pen.text(spot, str(digit), font=small, fill=INK, anchor="mm")
            pen.line((x + 98 * sin(a), y - 98 * cos(a), x + 108 * sin(a), y - 108 * cos(a)), INK, 6)
        needle(pen, x, y, 36 * turned)
    if flow is not None:
        flow_wheel(image, 560, 560, flow)
    return image


def photo(image: Image.Image, color: tuple[float, float, float] = (1, 1, 1)) -> Image.Image:
    pixels = np.asarray(image).astype(np.float32) * np.array(color)
    height, width = pixels.shape[:2]
    y, x = np.mgrid[:height, :width]
    light = 0.55 + 0.45 * np.exp(-((x - width / 2) ** 2 + (y - height / 2) ** 2) / 2 / 500**2)
    pixels = cv2.GaussianBlur(pixels * light[..., None], (0, 0), 1.2)
    pixels += np.random.default_rng(5).normal(0, 3, pixels.shape)
    return Image.fromarray(np.clip(pixels, 0, 255).astype(np.uint8))


def read(image: Image.Image) -> str | None:
    areas, _ = suggest_regions(image)
    frame = Frame("m", "c", 1, tuple(areas), image, image, (), datetime.now(UTC), None, None)
    return analyze(frame).candidate_value


@pytest.mark.parametrize("turn", [0, -79, 168])
def test_a_turned_photo_is_set_up_and_read_without_help(turn):
    image = orient(photo(meter()), turn)
    found = detect_orientation(image)
    assert found is not None
    assert not found[1]
    assert abs((found[0] + turn + 180) % 360 - 180) <= 3
    assert read(orient(image, *found)) == "3584.2695"


@pytest.mark.parametrize("fraction", ["2613", "7613", "7638"])
def test_a_flow_wheel_is_no_dial_and_every_needle_counts(fraction):
    """An upright frame around a slanted needle is short, and so is a needle in the shadow."""
    image = meter(fraction, 0)
    light = np.ones((image.height, image.width, 1), np.float32)
    for place, (x, y) in list(enumerate(DIALS))[1:3]:
        a = radians(36 * int(fraction[place:].ljust(4, "0")) / 1000)
        cv2.circle(light, (round(x + 92 * sin(a)), round(y - 92 * cos(a))), 50, 0.2, -1)
    shaded = np.asarray(image) * cv2.GaussianBlur(light, (0, 0), 3)[..., None]
    image = photo(Image.fromarray(shaded.astype(np.uint8)))
    dials = [a for a in suggest_regions(image)[0] if a.kind == "dial"]
    assert len(dials) == len(DIALS)
    for a in dials:
        middle = a.x + a.width / 2, a.y + a.height / 2
        assert min(np.hypot(middle[0] - x, middle[1] - y) for x, y in DIALS) < 10
    assert read(image) == f"3584.{fraction}"


def test_a_red_spot_as_long_as_a_needle_is_no_dial():
    """A warm lamp is reflected by the glass, next to the edge of its own light."""
    image = meter()
    pen = ImageDraw.Draw(image)
    pen.arc((500, 480, 680, 680), 100, 300, fill=(150, 152, 150), width=10)
    pen.ellipse((530, 540, 666, 616), fill=(214, 120, 120))
    circles, _ = find_numbered_dials(image, 255 - flatten(image))
    assert len(circles) == len(DIALS)
    for x, y, _ in circles:
        assert min(np.hypot(x - a, y - b) for a, b in DIALS) < 8


def test_a_bold_zero_that_fills_its_frame_is_no_light_one():
    image = Image.new("RGB", (74, 114), PAPER)
    pen = ImageDraw.Draw(image)
    pen.rounded_rectangle((3, 14, 70, 100), radius=22, fill=INK)
    pen.rounded_rectangle((25, 32, 47, 82), radius=5, fill=PAPER)
    assert on_dark_wheel(image)
    assert whole_digit(image, dark=False) == 0


def test_violet_light_does_not_move_the_decimal_point():
    assert read(photo(meter(), (1, 0.62, 0.95))) == "3584.2695"


@pytest.mark.parametrize("digit", range(10))
def test_a_digit_is_read_although_the_shadow_of_its_window_touches_it(digit):
    match = match_digit(window(digit))
    assert match is not None
    assert match[0] == digit


@pytest.mark.parametrize("digit", [0, 8])
@pytest.mark.parametrize("band", [0.6, 0.66, 0.72, 0.76])
def test_a_reflection_across_a_digit_never_turns_it_into_another(digit, band):
    match = match_digit(window(digit, band))
    assert match is None or match[1] < 0.03 or match[0] == digit


def test_a_reflection_close_to_the_upper_edge_of_the_window_is_closed():
    ink = np.zeros((64, 48), np.float32)
    ink[1:4, 14:34] = ink[7:50, 14:34] = 1
    assert (_bridged(ink, 0.45)[1:50, 14:34] == 1).all()


@pytest.mark.parametrize("angle", range(0, 360, 30))
@pytest.mark.parametrize("size", [100, 110, 118])
def test_a_wide_needle_points_to_its_tip_whatever_the_size_of_the_frame(angle, size):
    dial = Image.new("RGB", (240, 240), PAPER)
    needle(ImageDraw.Draw(dial), 120, 120, angle)
    found = pointer_angle(dial.crop((120 - size, 120 - size, 120 + size, 120 + size)))
    assert found is not None
    assert abs((found - angle + 180) % 360 - 180) <= 5


@pytest.mark.parametrize("angle", range(0, 360, 30))
def test_a_wide_needle_is_measured_although_a_number_covers_its_tip(angle):
    dial = Image.new("RGB", (240, 240), PAPER)
    needle(ImageDraw.Draw(dial), 120, 120, angle)
    # The number is printed on the glass. Little of the red shows through it.
    along = sin(radians(angle)), -cos(radians(angle))
    y, x = np.mgrid[:240, :240] - 120
    pixels = np.array(dial)
    red = pixels[..., 0] > 1.5 * pixels[..., 1]
    pixels[red & (x * along[0] + y * along[1] > 28)] = (104, 32, 32)
    found = _red_direction(Image.fromarray(pixels))
    assert found is not None
    assert abs((found - angle + 180) % 360 - 180) <= 5


def test_a_photo_without_any_light_has_no_numbered_dials():
    assert suggest_regions(Image.new("RGB", (640, 480))) == ([], [])


def test_a_wide_needle_does_not_pull_the_scale_towards_itself():
    """The numbers lie on the glass above the needle and drop a shadow on the dial."""
    image = Image.new("RGB", (1400, 1200), PAPER)
    pen = ImageDraw.Draw(image)
    small = ImageFont.load_default(size=30)
    for x, y in DIALS:
        for digit in range(10):
            a = radians(36 * digit)
            spot = x - 44 + 73 * sin(a), y + 8 - 73 * cos(a)
            pen.text(spot, str(digit), font=small, fill=(128, 130, 128), anchor="mm")
        needle(pen, x - 22, y + 4, 246)
        for digit in range(10):
            a = radians(36 * digit)
            spot = x + 73 * sin(a), y - 73 * cos(a)
            pen.text(spot, str(digit), font=small, fill=INK, anchor="mm")
    # Most of a photo can be dark around the meter.
    framed = Image.new("RGB", (2400, 1800), (0, 0, 0))
    framed.paste(image, (500, 300))
    circles, similarity = find_numbered_dials(framed, 255 - flatten(framed))
    assert similarity > 0.7
    assert len(circles) == len(DIALS)
    for x, y, _ in circles:
        assert min(np.hypot(x - 500 - a, y - 300 - b) for a, b in DIALS) < 6


def test_the_outline_of_a_bold_zero_is_widened_to_the_windows_beside_it():
    row = [_Cell(26, 20, 52, 90), *(_Cell(5 + 116 * i, 20, 94, 94) for i in range(1, 5))]
    assert _even(row) == [_Cell(5, 20, 94, 90), *row[1:]]
