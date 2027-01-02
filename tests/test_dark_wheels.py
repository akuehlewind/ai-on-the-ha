"""Read gas meters with light digits on black wheels, reflections and a scale on the last wheel."""

from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from backend.app.imaging import orient
from backend.recognition.analysis import Frame, analyze, whole_digit
from backend.recognition.carry import resting_digits
from backend.recognition.hidden import (
    has_scale,
    hidden_pair_scores,
    on_dark_wheel,
    read_dark_wheel,
    read_hidden_turn,
)
from backend.recognition.layout import detect_orientation
from backend.recognition.proposals import suggest_regions
from backend.recognition.turning import Turn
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
        found.append(read_dark_wheel(finished(image)))
    assert all(value in (None, digit) for digit, value in enumerate(found))
    assert sum(value is not None for value in found) >= 6


@pytest.mark.parametrize("right", (False, True))
def test_a_wide_reflection_at_the_side_gives_no_wrong_digit(right):
    """The glass mirrors a light from top to bottom, and the wheel a thin line across."""
    found = []
    for digit in range(10):
        image = np.asarray(wheel(digit, frame=True)).astype(float)
        fade = np.clip((32 - np.arange(70)) / 12, 0, 1)[None, :, None]
        haze = 205 * (fade[:, ::-1] if right else fade)
        image = np.maximum(image, haze + image * (1 - haze / 255))
        image[30:33, 7:64] = 250
        found.append(read_dark_wheel(finished(Image.fromarray(np.uint8(np.clip(image, 0, 255))))))
    assert all(value in (None, digit) for digit, value in enumerate(found))
    assert sum(value is not None for value in found) >= 3


def test_the_lines_of_a_scale_are_no_part_of_the_digit():
    found = []
    for digit in range(10):
        image = Image.new("RGB", (92, 90), BLACK)
        image.paste(wheel(digit), (11, 0))
        pen = ImageDraw.Draw(image)
        for y in range(4, 90, 14):
            pen.rectangle((0, y, 10, y + 2), fill=LIGHT)
            pen.rectangle((81, y, 91, y + 2), fill=LIGHT)
        found.append(read_dark_wheel(finished(image)))
    assert all(value in (None, digit) for digit, value in enumerate(found))
    assert sum(value is not None for value in found) >= 8


def test_parts_of_two_digits_are_no_digit():
    for digit in range(10):
        for part in (0.35, 0.5, 0.65):
            assert read_dark_wheel(finished(wheel(digit, part))) is None


def test_only_light_ink_on_a_dark_wheel_is_compared():
    paper = Image.fromarray(255 - np.asarray(wheel(4)))
    assert on_dark_wheel(wheel(4)) and not on_dark_wheel(paper)
    assert read_dark_wheel(paper) is None
    assert whole_digit(paper) == 4
    for image in (Image.new("RGB", (8, 8)), Image.new("RGB", (70, 90)), Image.new("RGB", (9, 90))):
        assert not on_dark_wheel(image)
        assert read_dark_wheel(image) is None


def test_a_mostly_covered_digit_stays_open():
    image = wheel(8)
    ImageDraw.Draw(image).rectangle((0, 0, 69, 50), fill=LAMP)
    assert whole_digit(image) is None
    image = wheel(8)
    ImageDraw.Draw(image).rectangle((0, 0, 30, 89), fill=LAMP)
    ImageDraw.Draw(image).rectangle((38, 0, 69, 89), fill=LAMP)
    assert whole_digit(image) is None


def glare(image: Image.Image, center: int, thick: int, slant: int = 0) -> Image.Image:
    """Draw a lamp that is mirrored along the highest line of the wheel."""
    page = np.asarray(image).astype(np.float32)
    rows = np.arange(page.shape[0])[:, None] - center
    rows = rows - slant * np.linspace(-0.5, 0.5, page.shape[1])
    line = np.exp(-(np.abs(rows / thick) ** 3))[:, :, None]
    return Image.fromarray(np.clip(page + line * (215 - 0.6 * page), 0, 255).astype(np.uint8))


@pytest.mark.parametrize("thick", (2, 4))
@pytest.mark.parametrize("slant", (0, 5))
def test_a_mirrored_line_never_changes_a_digit(thick, slant):
    found = []
    for digit in range(10):
        for center in (40, 48):
            image = glare(finished(wheel(digit)), center, thick, slant)
            found.append((digit, whole_digit(image)))
    assert all(value in (None, digit) for digit, value in found)
    # The more the line covers, the more digits stay open.
    assert sum(value is not None for _, value in found) >= {2: 14, 4: 8}[thick]


def scale_wheel(digit: int, part: float, mirror: int | None = None) -> Image.Image:
    """Draw the last wheel between two digits, with an optional mirror in its 6."""
    image = Image.new("RGB", (70, 90), BLACK)
    pen = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=72)
    for row in (-1, 0, 1, 2):
        center = 45 + (row - part) * 74
        pen.text((35, center), str((digit + row) % 10), font=font, fill=LIGHT, anchor="mm")
        if mirror is not None and (digit + row) % 10 == 6:
            pen.ellipse((20, center - 7, 50, center + 27), fill=(mirror,) * 3)
    return finished(image)


@pytest.mark.parametrize("lamp", (False, True))
def test_a_wheel_between_two_digits_shows_the_upper_one(lamp):
    found = []
    for digit in range(10):
        for part in (0.35, 0.5, 0.65):
            image = scale_wheel(digit, part)
            turn = read_hidden_turn(glare(image, 45, 2) if lamp else image, True)
            found.append((digit, part, turn))
    clear = [(digit, part, turn) for digit, part, turn in found if turn is not None]
    assert all(turn.digit == digit for digit, _, turn in clear)
    assert all(abs(turn.part - part) < 0.15 for _, part, turn in clear)
    assert len(clear) >= 20


def test_the_mirror_for_sensors_does_not_hide_the_last_digit():
    found = []
    for light in (60, 110, 200):
        for digit in (5, 6):
            for part in (0.5, 0.65):
                image = scale_wheel(digit, part, light)
                scores = hidden_pair_scores(image, True)
                assert scores is not None and scores[0].max() <= 1.01
                turn = read_hidden_turn(image, True)
                found.append((digit, None if turn is None else turn.digit))
    assert all(value in (None, digit) for digit, value in found)
    assert sum(value is not None for _, value in found) >= 10


def test_a_covered_wheel_between_two_digits_stays_open():
    image = scale_wheel(3, 0.5)
    ImageDraw.Draw(image).rectangle((0, 12, 69, 78), fill=LAMP)
    assert read_hidden_turn(image, True) is None
    assert read_hidden_turn(Image.new("RGB", (70, 90)), True) is None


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


def test_a_register_that_leaves_the_photo_gives_no_wrong_register():
    """The camera slipped sideways: the first wheels are missing, the barcode is still there."""
    photo = photograph(METER, Decimal("12078.516"), NORMAL)
    areas, _ = suggest_regions(photo)
    assert [area.decimal_place for area in areas] == PLACES
    first, second = areas[0], areas[1]
    whole = photo.crop((first.x - second.width, 0, photo.width, photo.height))
    assert [area.decimal_place for area in suggest_regions(whole)[0]] == PLACES
    for left in (first.x + first.width // 2, second.x - 2, second.x + second.width // 2):
        assert suggest_regions(photo.crop((left, 0, photo.width, photo.height))) == ([], [])


def barcode() -> Image.Image:
    """Bars of one height, where single ones in an even rhythm look like the digit 1."""
    image = Image.new("RGB", (900, 600), (222, 222, 214))
    pen = ImageDraw.Draw(image)
    left = 300
    # n is narrow and w is wide. Bars and gaps take turns.
    for index, size in enumerate("nwwnnwnwwnwnnnwnnwnwwnnwnnw"):
        width = {"n": 6, "w": 16}[size] + 2 * (index % 2)
        if index % 2 == 0:
            pen.rectangle((left, 250, left + width - 1, 339), fill=(70, 70, 68))
        left += width
    return finished(image)


def test_a_barcode_is_no_register():
    assert detect_orientation(barcode()) is None
    assert suggest_regions(barcode()) == ([], [])


@pytest.mark.parametrize("turn", (0, 90))
def test_a_dim_photo_is_enough_to_find_and_read_the_register(turn):
    value = Decimal("12078.516")
    photo = photograph(METER, value, NORMAL)
    dim = photo.point(lambda light: round(0.35 * light)).rotate(turn, expand=True)
    found = detect_orientation(dim)
    assert found is not None and abs((found[0] - turn + 180) % 360 - 180) <= 3 and not found[1]
    assert reading(orient(dim, *found, False)) == (PLACES, str(value))


def test_a_mirrored_line_across_the_register_gives_no_wrong_value():
    value = Decimal("80308.508")
    photo = photograph(METER, value, NORMAL)
    areas, _ = suggest_regions(photo)
    first, last = areas[0], areas[-1]
    box = first.x, first.y, last.x + last.width, last.y + last.height
    lit = glare(photo.crop(box), first.height // 2, 2)
    photo.paste(lit, box[:2])
    frame = Frame("m", "c", 1, tuple(areas), photo, photo, (), datetime.now(UTC), None, None)
    digits = [region.digit for region in analyze(frame).regions]
    assert all(a in (None, int(b)) for a, b in zip(digits, "80308508", strict=True))
    assert sum(digit is not None for digit in digits) >= 4


def test_a_wheel_behind_a_wide_reflection_stays_open():
    photo = photograph(METER, Decimal("12078.516"), NORMAL)
    areas, _ = suggest_regions(photo)
    covered = areas[2]
    # The reflection is not white, so only the neighbors show that this wheel is dark.
    photo.paste((150, 155, 160), covered.box())
    frame = Frame("m", "c", 1, tuple(areas), photo, photo, (), datetime.now(UTC), None, None)
    estimate = analyze(frame)
    assert estimate.candidate_value is None
    assert [region.digit for region in estimate.regions][:5] == [1, 2, None, 7, 8]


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


def lit_numeral(digit: int, matte: bool) -> Image.Image:
    """Draw a round numeral with a line of light that matte paint does not mirror."""
    font = ImageFont.load_default(size=86)
    page = Image.new("L", (70, 90))
    ImageDraw.Draw(page).text((35, 45), str(digit), font=font, fill=255, anchor="mm")
    ink = np.asarray(page, np.float32) / 255
    line = np.exp(-((np.abs(np.arange(90) - 45) / 3.5) ** 3))[:, None]
    light = 25 + 125 * ink + 200 * line * (1 - ink if matte else 1)
    rgb = np.repeat(np.clip(light, 0, 255)[:, :, None], 3, axis=2)
    return finished(Image.fromarray(rgb.astype(np.uint8)))


def test_a_line_of_light_shows_where_matte_paint_is():
    assert read_dark_wheel(lit_numeral(0, True)) == 0
    for matte in (True, False):
        found = [read_dark_wheel(lit_numeral(digit, matte)) for digit in range(10)]
        assert all(value in (None, digit) for digit, value in enumerate(found))


def test_only_wheels_above_a_nine_can_turn():
    low = Turn(2, 0.8)
    assert resting_digits({1: low, 0: 0, -1: 1}, False) == {1: 3}
    assert resting_digits({1: Turn(3, 0.2), 0: 9, -1: 8}, False) == {1: 3}
    assert resting_digits({1: Turn(9, 0.8), 0: 4}, False) == {1: 0}
    # Here the wheel can be on its way, so the other wheels have to decide.
    assert resting_digits({1: low, 0: 9, -1: 9}, False) == {}
    assert resting_digits({1: Turn(2, 0.5), 0: 0}, False) == {}
    # A wheel with a scale never rests.
    assert resting_digits({0: 4, -1: low}, True) == {}
    assert resting_digits({0: 4, -1: low}, False) == {-1: 3}
    assert resting_digits({}, False) == {}


@pytest.mark.parametrize("places", (6, 8))
@pytest.mark.parametrize("move", (-9, 9))
def test_a_digit_can_rest_beside_the_middle_of_its_area(places, move):
    value = "12078.516"
    photo = photograph(METER, Decimal(value), NORMAL)
    areas, _ = suggest_regions(photo)
    low = tuple(replace(area, y=area.y + move) for area in areas[:places])
    frame = Frame("m", "c", 1, low, photo, photo, (), datetime.now(UTC), None, None)
    digits = [region.digit for region in analyze(frame).regions]
    assert all(a in (None, int(b)) for a, b in zip(digits, "12078516", strict=False))
    assert sum(digit is not None for digit in digits) >= places - 2


def test_a_wheel_without_scale_between_two_digits_stays_open():
    photo = photograph(METER, Decimal("12078.516"), NORMAL)
    areas = suggest_regions(photo)[0][:6]
    tenths = areas[-1]
    photo.paste(wheel(5, 0.5).resize((tenths.width, tenths.height)), (tenths.x, tenths.y))
    frame = Frame("m", "c", 1, tuple(areas), photo, photo, (), datetime.now(UTC), None, None)
    estimate = analyze(frame)
    assert estimate.candidate_value is None and estimate.regions[-1].digit is None


def test_a_digit_cut_off_by_the_housing_is_no_other_digit():
    for shift in (0, 10, 18):
        image = Image.new("RGB", (70, 90), BLACK)
        image.paste(wheel(9), (0, shift))
        ImageDraw.Draw(image).rectangle((43, 0, 69, 89), fill=BLACK)
        assert whole_digit(finished(image)) in (None, 9)
        turn = read_hidden_turn(finished(image))
        assert turn is None or 9 in (turn.digit, turn.digit + 1)


@pytest.mark.parametrize("sides", ((0,), (1,), (0, 1)))
def test_even_lines_beside_a_digit_are_a_scale(sides):
    image = wheel(4)
    assert not has_scale(image) and not has_scale(Image.new("RGB", (70, 90)))
    for side in sides:
        for y in range(4, 90, 15):
            ImageDraw.Draw(image).rectangle((61 * side, y, 61 * side + 8, y + 3), fill=LIGHT)
    assert has_scale(finished(image))
    uneven = wheel(4)
    for y in (4, 12, 40, 47):
        ImageDraw.Draw(uneven).rectangle((0, y, 8, y + 3), fill=LIGHT)
    assert not has_scale(finished(uneven))
