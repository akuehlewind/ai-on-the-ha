"""Read gas meters with light digits on black wheels, reflections and a scale on the last wheel."""

from datetime import UTC, datetime
from decimal import Decimal

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from backend.app.imaging import orient
from backend.recognition.analysis import Frame, analyze, whole_digit
from backend.recognition.hidden import is_covered, on_dark_wheel, read_hidden
from backend.recognition.layout import detect_orientation
from backend.recognition.proposals import suggest_regions
from backend.simulator.meters import METERS, photograph
from backend.simulator.photo import NORMAL, Shot, moved

METER = METERS["gas-dark"]
PLACES = [4, 3, 2, 1, 0, -1, -2, -3]
BLACK, LIGHT, LAMP = (22, 24, 28), (150, 164, 172), (255, 255, 255)


def wheel(digit: int, part: float = 0, frame: bool = False) -> Image.Image:
    image = Image.new("RGB", (70, 90), BLACK)
    pen = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=86)
    for row in (-1, 0, 1):
        center = 35, 45 + (row - part) * 82
        pen.text(center, str((digit + row) % 10), font=font, fill=LIGHT, anchor="mm")
    if frame:
        pen.rectangle((0, 0, 6, 89), fill=(190, 30, 40))
        pen.rectangle((64, 0, 69, 89), fill=(190, 30, 40))
    return image


def finished(image: Image.Image) -> Image.Image:
    return image.filter(ImageFilter.GaussianBlur(1))


def spot(image: Image.Image) -> None:
    ImageDraw.Draw(image).ellipse((10, 22, 26, 38), fill=LAMP)


def streak(image: Image.Image) -> None:
    ImageDraw.Draw(image).rectangle((0, 46, 69, 48), fill=(225, 228, 230))


def edge(image: Image.Image) -> None:
    """The housing covers the right side of the digit when the camera looks from the left."""
    ImageDraw.Draw(image).rectangle((47, 0, 69, 89), fill=BLACK)


@pytest.mark.parametrize("cover", (spot, streak, edge))
def test_a_covered_digit_is_read_or_left_open(cover):
    found = []
    for digit in range(10):
        image = wheel(digit, frame=cover in (spot, streak))
        cover(image)
        found.append(read_hidden(finished(image)))
    assert all(value in (None, digit) for digit, value in enumerate(found))
    assert sum(value is not None for value in found) >= 6


def test_the_lines_of_a_scale_are_no_part_of_the_digit():
    found = []
    for digit in range(10):
        image = Image.new("RGB", (92, 90), BLACK)
        image.paste(wheel(digit), (11, 0))
        pen = ImageDraw.Draw(image)
        for y in range(4, 90, 14):
            pen.rectangle((0, y, 10, y + 2), fill=LIGHT)
            pen.rectangle((81, y, 91, y + 2), fill=LIGHT)
        found.append(read_hidden(finished(image)))
    assert all(value in (None, digit) for digit, value in enumerate(found))
    assert sum(value is not None for value in found) >= 8


def test_parts_of_two_digits_are_no_digit():
    for digit in range(10):
        for part in (0.35, 0.5, 0.65):
            assert read_hidden(finished(wheel(digit, part))) is None


def test_only_light_ink_on_a_dark_wheel_is_compared():
    paper = Image.fromarray(255 - np.asarray(wheel(4)))
    assert on_dark_wheel(wheel(4)) and not on_dark_wheel(paper)
    assert read_hidden(paper) is None
    assert whole_digit(paper) == 4
    for image in (Image.new("RGB", (8, 8)), Image.new("RGB", (70, 90)), Image.new("RGB", (9, 90))):
        assert not on_dark_wheel(image)
        assert read_hidden(image) is None


def test_a_mostly_covered_digit_stays_open():
    image = wheel(8)
    ImageDraw.Draw(image).rectangle((0, 0, 69, 50), fill=LAMP)
    assert is_covered(image) and not is_covered(wheel(8))
    assert whole_digit(image) is None
    image = wheel(8)
    ImageDraw.Draw(image).rectangle((0, 0, 30, 89), fill=LAMP)
    ImageDraw.Draw(image).rectangle((38, 0, 69, 89), fill=LAMP)
    assert whole_digit(image) is None


def reading(image: Image.Image) -> tuple[list[int], str | None]:
    areas, uncertain = suggest_regions(image)
    assert not uncertain
    frame = Frame("m", "c", 1, tuple(areas), image, image, (), datetime.now(UTC), None, None)
    return [area.decimal_place for area in areas], analyze(frame).candidate_value


@pytest.mark.parametrize("turn", (0, 90, -90))
def test_the_register_is_found_beside_a_barcode(turn):
    value = Decimal("12078.516")
    photo = photograph(METER, value, moved(NORMAL, 3, 0.3)).rotate(turn, expand=True)
    found = detect_orientation(photo)
    assert found is not None and abs((found[0] - turn + 180) % 360 - 180) <= 3 and not found[1]
    assert reading(orient(photo, *found, False)) == (PLACES, str(value))


@pytest.mark.parametrize("value", ("14427.2509", "92675.6582", "48573.8843", "61353.8868"))
def test_the_last_wheel_moves_past_its_scale(value):
    places, found = reading(photograph(METER, Decimal(value), NORMAL))
    assert places == PLACES
    assert found is not None and abs(Decimal(found) - Decimal(value)) <= Decimal("0.001")


def test_a_last_wheel_behind_a_reflection_is_left_out():
    photo = photograph(METER, Decimal("12078.516"), NORMAL)
    areas, _ = suggest_regions(photo)
    last = areas[-1]
    lamp = last.x - 2, last.y - 4, last.x + last.width + 2, last.y + last.height + 4
    ImageDraw.Draw(photo).ellipse(lamp, fill=LAMP)
    assert reading(photo) == (PLACES[:-1], "12078.51")


@pytest.mark.parametrize("name", ["water-dials", "energy-wheels"])
def test_a_blurred_frame_does_not_turn_paper_into_a_dark_wheel(name):
    photo = photograph(METERS[name], Decimal("9685.2"), Shot(blur=2.6, seed=2))
    areas, _ = suggest_regions(photo)
    whole = [a for a in areas if a.kind == "digit" and a.decimal_place >= 0]
    assert whole
    assert not any(on_dark_wheel(photo.crop(a.box())) for a in whole)
