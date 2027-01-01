"""The last reading decides between similar digits, but never against the photo."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from backend.app import doubts
from backend.recognition import analysis
from backend.recognition.alignment import Area
from backend.recognition.analysis import Frame, Reading, choose_likely, settle
from backend.recognition.glyphs import likely_digits
from backend.recognition.proposals import suggest_regions
from backend.recognition.turning import Turn
from tests.test_doubts import Meter
from tests.test_layout import camera_photo, meter_face

START = datetime(2026, 3, 2, 6, tzinfo=UTC)
LIMIT = Decimal(5)
AREAS = tuple(
    Area(str(place), "", 0, 0, 20, 30, "digit" if place >= 0 else "dial", place)
    for place in range(3, -5, -1)
)


def read(shown, previous, minutes=0.5, turns=None, limit=LIMIT, **choices):
    """Read a value whose unclear wheels are question marks. `p2` are the choices of place 2."""
    frame = Frame(
        *("m", "c", 1, AREAS, None, None, ()),
        START + timedelta(minutes=minutes),
        None if previous is None else Decimal(previous),
        None if previous is None else START,
        limit=limit,
    )
    regions = [
        Reading(a.id, "", 20, 30, 0, None if c == "?" else int(c), None, False, "")
        for a, c in zip(AREAS, shown.replace(".", ""), strict=True)
    ]
    turns = turns or {}
    likely = {name[1:]: frozenset(digits) for name, digits in choices.items()}
    regions = choose_likely(frame, regions, turns, likely)
    _, positions = settle(frame, regions, turns)
    if len(positions) < len(regions):
        return None
    return "".join(str(p.digit) for p in positions)[:4] + "." + shown[-4:]


def test_only_a_possible_digit_is_chosen():
    assert read("4?67.3012", "4167.3000", p2=(1, 7)) == "4167.3012"
    assert read("?167.3012", "4167.3000", p3=(4, 9)) == "4167.3012"
    assert read("??67.3012", "4167.3000", p3=(4, 9), p2=(1, 7)) == "4167.3012"


def test_the_photo_has_to_show_the_digit():
    assert read("4?67.3012", "4167.3000", p2=(6, 8)) is None
    assert read("4?67.3012", "4167.3000", p2=()) is None
    assert read("4?67.3012", "4167.3000") is None
    # A clear digit stays, even if the value is impossible. The app checks it later.
    assert read("4867.3012", "4167.3000", p2=(1, 8)) == "4867.3012"
    assert read("???7.3012", "4167.3000", p3=(4,), p2=(1,), p1=(6,)) is None


def test_without_a_trusted_last_value_nothing_is_chosen():
    assert read("4?67.3012", None, p2=(1, 7)) is None
    assert read("4?67.3012", "4167.3000", limit=None, p2=(1, 7)) is None
    assert read("4?67.3012", "4167.3000", minutes=-5, p2=(1, 7)) is None


def test_several_possible_digits_wait_for_the_next_photo():
    # Within a day, up to 120 m³ are possible.
    assert read("4?67.3012", "4167.3000", minutes=1440, p2=(1, 2)) is None
    # The right digit could also be missing in the choices.
    assert read("4?67.3012", "4167.3000", minutes=1440, p2=(1, 7)) is None
    assert read("?167.3012", "4167.3000", minutes=1440, p3=(4, 9)) == "4167.3012"
    assert read("416?.3012", "4167.3000", minutes=60, p0=(7, 8)) is None
    assert read("416?.3012", "4167.3000", minutes=10, p0=(7, 8)) == "4167.3012"


@pytest.mark.parametrize(
    ("previous", "shown", "choices", "value"),
    (
        ("4599.9900", "4?00.0100", {"p2": (5, 6)}, "4600.0100"),
        ("4699.9900", "4?00.0100", {"p2": (6, 7)}, "4700.0100"),
        ("4599.9900", "4?99.9950", {"p2": (5, 6)}, "4599.9950"),
        ("4599.9900", "4?00.0100", {"p2": (5, 8)}, None),
        ("4167.9900", "416?.0100", {"p0": (6, 8)}, "4168.0100"),
        ("9999.9900", "?000.0100", {"p3": (0, 8)}, None),
    ),
)
def test_a_number_that_carries_over_is_followed(previous, shown, choices, value):
    assert read(shown, previous, **choices) == value


def test_a_wheel_between_two_digits_still_waits():
    assert read("4?6?.3012", "4167.3000", p2=(1, 7), turns={"0": Turn(7, 0.5)}) is None


def test_a_wrong_last_value_cannot_confirm_itself(tmp_path):
    """Clear photos show 4167, unclear ones could also be the wrong 4867."""
    meter = Meter(tmp_path)
    try:
        with meter.store.db:
            doubts.readings.add(
                meter.store, "m", "4867.3000", doubts.readings.INITIAL, "2026-03-02T05:55:00Z"
            )

        accepted = None
        for i in range(1, 900):
            value = f"4167.{3000 + i}"
            if i % 4 > 1:
                # Without the last value, this photo gives no reading.
                current = meter.store.one("SELECT * FROM meters")
                assert not doubts.trusted(meter.store, current, doubts.face(AREAS))
            elif meter.photo(5 * i, value) is True:
                accepted = value
                break
        assert accepted and meter.value == accepted
    finally:
        meter.store.close()


def test_a_photo_that_disagrees_ends_the_help_until_the_next_clear_one(tmp_path):
    meter = Meter(tmp_path)
    try:
        meter.known("4167.3000")

        def trusted():
            current = meter.store.one("SELECT * FROM meters")
            return doubts.trusted(meter.store, current, doubts.face(AREAS))

        assert trusted()
        assert meter.photo(5, "4867.3010") == doubts.TOO_FAST
        assert not trusted()
        assert meter.photo(10, "4167.3013") is True
        assert trusted()
        # A dial that falls back a little is no disagreement.
        assert meter.photo(15, "4167.3012") == doubts.BELOW
        assert trusted()
    finally:
        meter.store.close()


@pytest.mark.parametrize("digit", range(10))
def test_an_unclear_digit_is_among_the_likely_ones(digit):
    window = Image.new("L", (49, 77), 200)
    font = ImageFont.load_default(size=60)
    ImageDraw.Draw(window).text((24, 38), str(digit), font=font, fill=60, anchor="mm")
    assert digit in likely_digits(window.filter(ImageFilter.GaussianBlur(2)))
    assert likely_digits(Image.new("L", (49, 77), 200)) == frozenset()
    assert likely_digits(window.resize((8, 8))) == frozenset()


@pytest.mark.parametrize(
    ("previous", "confirmed", "value"),
    (("482.1380", True, "482.1384"), ("482.1380", False, None), (None, True, None)),
)
def test_a_photo_with_an_unclear_wheel_is_read_with_the_last_value(
    monkeypatch, previous, confirmed, value
):
    photo = camera_photo(meter_face())
    areas, _ = suggest_regions(photo)
    hundreds = next(a for a in areas if a.decimal_place == 2)
    read_wheel = analysis.read_wheel
    calls = iter(a for a in areas if a.kind == "digit")
    monkeypatch.setattr(
        analysis,
        "read_wheel",
        lambda image, known: None if next(calls) == hundreds else read_wheel(image, known),
    )
    monkeypatch.setattr(analysis, "read_printed_digit", lambda *_: None)
    if not confirmed:
        # The shape of another wheel does not fit to its digit.
        monkeypatch.setattr(analysis, "confirms_digit", lambda image, digit: digit != 8)
    frame = Frame(
        *("m", "c", 1, tuple(areas), photo, photo, (), START + timedelta(minutes=5)),
        previous and Decimal(previous),
        previous and START,
        limit=LIMIT,
    )
    assert analysis.analyze(frame).candidate_value == value
