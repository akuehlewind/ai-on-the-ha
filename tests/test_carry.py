"""Wheels that turn to the next number while the first dial goes from 9 to 0."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import cache

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from backend.recognition.alignment import Area
from backend.recognition.analysis import WHEEL_MOVING, Frame, Reading, analyze, choose_turns
from backend.recognition.carry import settle_wheels
from backend.recognition.glyphs import drawn_digits
from backend.recognition.proposals import suggest_regions
from backend.recognition.turning import Turn, likely_turns, read_turn
from backend.simulator.meters import METERS, photograph
from backend.simulator.photo import NORMAL, Shot, moved

SHOTS = {
    "sharp": NORMAL,
    "blurred": Shot(blur=1.8, noise=3),
    "dark": Shot(light=0.35, tint=1, falloff=0.6, noise=4, quality=70),
    "bright": Shot(light=1.35),
}


def settled(wheels, tenths, previous):
    """Read wheels from left to right, where a pair stands for a wheel between two digits."""
    parts = wheels.split()
    shown = {
        len(parts) - 1 - i: Turn(int(part[0]), 0.5) if "|" in part else int(part)
        for i, part in enumerate(parts)
    }
    dials = {-1 - i: int(digit) for i, digit in enumerate(tenths)}
    found = settle_wheels(shown, dials, previous and Decimal(previous))
    return found and "".join(str(found[place]) for place in sorted(found, reverse=True))


@pytest.mark.parametrize(
    ("wheels", "tenths", "previous", "expected"),
    [
        # The wheel already shows the 8, but the dials have not passed zero.
        ("4 1 6 8", "9658", "4167.9310", "4167"),
        ("4 1 6 8", "9964", "4167.9310", "4167"),
        ("4 1 6 8", "9964", None, "4167"),
        ("4 1 6 8", "0012", "4167.9964", "4168"),
        # The wheel has not started yet.
        ("4 1 6 7", "9120", "4167.8990", "4167"),
        ("4 1 6 7", "9500", "4167.9310", "4167"),
        # Between two digits, the dial decides which one counts.
        ("4 1 6 7|8", "9500", "4167.9310", "4167"),
        ("4 1 6 7|8", "0010", "4167.9990", "4168"),
        ("4 1 6 7|8", "4000", "4167.3900", None),
        ("4 1 6 7|8", "9500", None, None),
        # Several wheels turn together, and not all of them can be read equally well.
        ("4 1 6|7 9|0", "9600", "4169.9300", "4169"),
        ("4 1 7 9|0", "9600", "4169.9300", "4169"),
        ("4 1 7 0", "9900", "4169.9300", "4169"),
        ("5 0 0 0", "9900", "4999.9300", "4999"),
        ("0 0 0 0", "9900", "9999.9300", "9999"),
        # The parts do not belong together or do not follow the last value.
        ("4 1 6|7 3|4", "9600", "4163.9300", None),
        ("4 1 6 2|3", "9600", "4167.9300", None),
        ("4 1 6 8", "9600", "4166.2000", None),
        ("4 1 6 9|0", "9600", "4167.9300", None),
        # A reading below the last value keeps its digits, so that the reason can be shown.
        ("4 1 6 7", "9200", "4168.9000", "4167"),
        ("4 1 6 8", "1307", "4168.9964", "4168"),
        # A single dial cannot tell how far the wheel is.
        ("4 1 6 8", "9", "4167.8", "4167"),
        ("4 1 6 8", "9", None, None),
        # Without dials, wheels that stand still are read as they are.
        ("4 1 6 8", "", "4167", "4168"),
        # The last wheel of a gas meter never stops, so it has only passed its upper digit.
        ("4 1 6 7|8", "", "4167", "4167"),
        ("4 1 6 7|8", "", None, "4167"),
        ("4 1 6|7 9|0", "", "4168", "4169"),
        ("4 1 7 9|0", "", "4168", "4169"),
        # The third wheel can only move together with the last one.
        ("4 1 6|7 3|4", "", "4163", None),
        ("4 1 6|7 9|0", "", None, None),
    ],
)
def test_wheels_and_dials_belong_to_the_same_number(wheels, tenths, previous, expected):
    assert settled(wheels, tenths, previous) == expected


def window(digit, part):
    """A strip with a digit and the next one behind a window."""
    image = Image.new("L", (124, 168), 215)
    font = ImageFont.load_default(size=120)
    for row in range(2):
        center = 62, 168 * (0.5 + row - part)
        text = str((digit + row) % 10)
        ImageDraw.Draw(image).text(center, text, font=font, fill=35, anchor="mm")
    return image.resize((41, 56), Image.Resampling.LANCZOS)


@pytest.mark.parametrize("part", (0.4, 0.5, 0.6))
def test_both_parts_of_a_turning_wheel_name_the_pair(part):
    found = [read_turn(window(digit, part)) for digit in range(10)]
    # A few pairs look alike in some positions. They are left open instead of guessed.
    assert sum(turn is not None for turn in found) >= 6
    for digit, turn in enumerate(found):
        assert turn is None or turn.digit == digit and abs(turn.part - part) < 0.1


def test_parts_that_do_not_follow_each_other_are_refused():
    mixed = window(8, 0.5)
    mixed.paste(window(1, 0.5).crop((0, 28, 41, 56)), (0, 28))
    turn = read_turn(mixed)
    assert turn is None
    assert read_turn(Image.new("L", (41, 56), 200)) is None
    assert read_turn(Image.new("L", (8, 8))) is None
    assert read_turn(Image.new("L", (12, 60))) is None


@cache
def reference(shot):
    photo = photograph(METERS["water-dials"], Decimal("4162.2385"), SHOTS[shot])
    return photo, tuple(suggest_regions(photo)[0])


def read(shot, value, carry, previous, seed=1):
    first, areas = reference(shot)
    later = photograph(METERS["water-dials"], value, moved(SHOTS[shot], seed, 0.3), carry=carry)
    now = datetime.now(UTC)
    before = previous and Decimal(previous)
    # After a long pause, the highest allowed consumption no longer stops a wrong step.
    since = now - timedelta(hours=2) if before else None
    return analyze(Frame("m", "c", 1, areas, later, first, (), now, before, since, True))


def test_a_wheel_ahead_of_its_dial_does_not_add_a_whole_unit():
    found = read("sharp", Decimal("4167.9658"), 1, "4167.9310")
    assert found.candidate_value == "4167.9658"
    # The step is too large to tell both numbers apart, so the next photo has to decide.
    unclear = read("sharp", Decimal("4167.9658"), 1, "4166.2000")
    assert unclear.candidate_value is None
    assert [r.guidance for r in unclear.regions if r.digit is None] == [WHEEL_MOVING]


@pytest.mark.parametrize("shot", SHOTS)
def test_a_full_carry_never_gives_a_wrong_value(shot):
    correct = 0
    # One wheel, two wheels and all wheels turn.
    cases = [(number, step) for number in (4167, 4169, 4999) for step in (0, 3, 5, 7, 10)]
    for seed, (number, step) in enumerate(cases):
        value = number + Decimal("0.9035") + step * Decimal("0.009")
        found = read(shot, value, step / 10, value - Decimal("0.02"), seed).candidate_value
        assert found is None or abs(Decimal(found) - value) <= Decimal("0.0002")
        correct += found is not None
    assert correct >= 0.7 * len(cases)


def narrow_window(digit, part):
    """Square numerals as on many water meters, where the upper half of an 8 has left."""
    drawn = np.full((504, 124), 215, np.uint8)
    for row in range(2):
        top = round(168 * (row + 1 - part)) + 29
        ink = cv2.resize(drawn_digits()[(digit + row) % 10][4], (72, 110))
        drawn[top : top + 110, 26:98] -= (ink * 0.7).astype(np.uint8)
    image = Image.fromarray(drawn[168:336]).resize((50, 80), Image.Resampling.LANCZOS)
    return image.filter(ImageFilter.GaussianBlur(1.2))


def test_the_closed_lower_half_tells_an_eight_from_a_nine():
    turn = read_turn(narrow_window(8, 0.4))
    assert turn is not None and turn.digit == 8
    # A 9 is open at the bottom. Both pairs stay possible, and nothing is guessed.
    assert {turn.digit for turn in likely_turns(narrow_window(9, 0.4))} >= {9}


@pytest.mark.parametrize("part", (0.3, 0.4, 0.5, 0.6, 0.7))
def test_the_right_pair_is_always_among_the_similar_ones(part):
    for digit in range(10):
        assert digit in {turn.digit for turn in likely_turns(narrow_window(digit, part))}


def chosen(previous, minutes, limit="5", pairs=(8, 9), ten=1):
    now = datetime.now(UTC)
    places = {"ten": ten, "one": 0, "dial": -1}
    areas = tuple(
        Area(name, name, 0, 0, 9, 9, "dial" if place < 0 else "digit", place)
        for name, place in places.items()
    )
    digits = {"ten": 1, "one": None, "dial": 9}
    regions = [Reading(name, name, 9, 9, 0, digits[name], None, True, "") for name in places]
    blank = Image.new("L", (9, 9))
    frame = Frame("m", "c", 1, areas, blank, blank, (), now, Decimal(previous),
                  now - timedelta(minutes=minutes), True, limit and Decimal(limit))  # fmt: skip
    rivals = {"one": tuple(Turn(digit, 0.5) for digit in pairs)}
    return {name: turn.digit for name, turn in choose_turns(frame, regions, {}, rivals).items()}


def test_the_count_decides_between_similar_pairs():
    assert chosen("18.9", 5) == {"one": 8}
    assert chosen("19.9", 5) == {"one": 9}
    # None of them continues the last value.
    assert chosen("16.9", 5) == {}
    # A turn can take hours. Only the lower number is possible then, so no unit is added.
    assert chosen("18.9", 6 * 60) == {"one": 8}
    assert chosen("18.2", 6 * 60) == {}
    assert chosen("18.9", 25 * 60) == {}
    assert chosen("18.9", -1) == {}
    # The last value is in doubt, so it must not confirm itself.
    assert chosen("18.9", 5, limit=None) == {}
    # Areas with a gap between their decimal places give no value.
    assert chosen("18.9", 5, ten=2) == {}


@pytest.mark.parametrize("digit", range(10))
def test_every_change_of_the_last_wheel_is_read(digit):
    _, areas = reference("sharp")
    wheel = next(area for area in areas if area.decimal_place == 0)
    value = Decimal(4160 + digit) + Decimal("0.9427")
    photo = photograph(METERS["water-dials"], value, SHOTS["sharp"])
    now = datetime.now(UTC)
    for part in (0.35, 0.5, 0.65):
        shown = photo.copy()
        window = narrow_window(digit, part).resize((wheel.width, wheel.height))
        shown.paste(window.convert("RGB"), (wheel.x, wheel.y))
        frame = Frame("m", "c", 1, areas, shown, shown, (), now, value - Decimal("0.01"),
                      now - timedelta(minutes=5), True, Decimal(5))  # fmt: skip
        assert analyze(frame).candidate_value == str(value)
