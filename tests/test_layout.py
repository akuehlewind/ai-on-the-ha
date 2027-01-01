"""Find registers in photos as they come from a camera inside a dark housing."""

from datetime import UTC, datetime
from math import cos, radians, sin

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from backend.app.imaging import orient
from backend.recognition.alignment import Area
from backend.recognition.analysis import Frame, analyze
from backend.recognition.glyphs import _WHEEL_STROKES, match_digit, read_wheel
from backend.recognition.layout import detect_orientation, find_dials, flatten
from backend.recognition.outline import find_outline
from backend.recognition.proposals import suggest_regions

READING = "00482"
POINTERS = (50, 138, 303, 155)


def wheel_digit(pen: ImageDraw.ImageDraw, digit: int, x: float, y: float) -> None:
    for line in _WHEEL_STROKES[digit]:
        points = [(x - 12 + 4 * u, y - 23 + 4.6 * v) for u, v in line]
        pen.line(points, fill=(25, 28, 30), width=7, joint="curve")


def meter_face() -> Image.Image:
    """Draw a water meter with unframed wheels, dark bars beside them and four dials."""
    image = Image.new("RGB", (1200, 900), (120, 125, 130))
    pen = ImageDraw.Draw(image)
    pen.ellipse((260, 110, 960, 810), fill=(215, 222, 215), outline=(60, 60, 60), width=6)
    pen.text((560, 210), "WATER  Q3 4", font=ImageFont.load_default(size=30), fill=(40, 40, 40))
    pen.text((500, 370), "48213975", font=ImageFont.load_default(size=44), fill=(80, 80, 80))
    for i, digit in enumerate(READING):
        x = 440 + 60 * i
        if i < 2:
            pen.line((x - 26, 270, x - 26, 326), fill=(30, 30, 30), width=4)
        wheel_digit(pen, int(digit), x, 300)
    small = ImageFont.load_default(size=21)
    for (x, y), angle in zip(
        ((830, 470), (750, 625), (585, 680), (415, 590)), POINTERS, strict=True
    ):
        pen.ellipse((x - 70, y - 70, x + 70, y + 70), outline=(30, 30, 30), width=3)
        for digit in range(10):
            a = radians(36 * digit)
            place = x + 50 * sin(a), y - 50 * cos(a)
            pen.text(place, str(digit), font=small, fill=(30, 30, 30), anchor="mm")
        a = radians(angle)
        side = 20 * cos(a), 20 * sin(a)
        tip = x + 62 * sin(a), y - 62 * cos(a)
        red = (150, 35, 45)
        pen.polygon(((x - side[0], y - side[1]), tip, (x + side[0], y + side[1])), fill=red)
        pen.ellipse((x - 21, y - 21, x + 21, y + 21), fill=red)
    return image


def camera_photo(image: Image.Image, light: float = 1.0) -> Image.Image:
    """Add the glare, blue cast, falloff and line noise of a small camera with a lamp."""
    pixels = np.asarray(image).astype(np.float32)
    height, width = pixels.shape[:2]
    y, x = np.mgrid[:height, :width]
    falloff = 0.25 + 0.6 * np.exp(-((x - width / 2) ** 2 + (y - height / 2) ** 2) / 2 / 330**2)
    pixels *= (falloff * light)[..., None] * np.array([0.55, 0.75, 0.85])
    pixels += (5 * np.sin(y * 2 * np.pi / 7))[..., None] * np.array([0.3, 0.6, 1])
    pixels += np.random.default_rng(7).normal(0, 3, pixels.shape)
    pixels += np.array([4, 6, 14])
    glare = 150 * light * np.exp(-((x - 585) ** 2 + (y - 510) ** 2) / 2 / 45**2)
    pixels += glare[..., None]
    return Image.fromarray(np.clip(cv2.GaussianBlur(pixels, (0, 0), 1), 0, 255).astype(np.uint8))


def read(photo: Image.Image) -> str | None:
    areas, _ = suggest_regions(photo)
    frame = Frame("m", "c", 1, tuple(areas), photo, photo, (), datetime.now(UTC), None, None)
    return analyze(frame).candidate_value


@pytest.mark.parametrize(
    ("turn", "mirror", "light"),
    [
        (0, False, 1),
        (90, False, 0.35),
        (180, False, 0.6),
        (-90, False, 1.3),
        (0, True, 1),
        (33, False, 1),
        (-140, False, 0.5),
    ],
)
def test_dark_and_turned_photos_are_set_up_without_help(turn, mirror, light):
    photo = orient(camera_photo(meter_face(), light), turn, mirror)
    found = detect_orientation(photo)
    assert found is not None
    rotation, flip = found
    assert flip is mirror
    expected = turn if mirror else -turn
    assert abs((rotation - expected + 180) % 360 - 180) <= 2
    assert read(orient(photo, rotation, flip)) == "482.1384"


@pytest.mark.parametrize("turn", [0, 180])
def test_digits_that_look_alike_upside_down_do_not_turn_the_photo(monkeypatch, turn):
    """00808 reads as 80800 upside down. The dials below the wheels show which way is up."""
    monkeypatch.setitem(globals(), "READING", "00808")

    def scale(ink, dials, mirror):
        """A blurred scale can resemble an upright one slightly more when it is upside down."""
        upside_down = sum(dial.y for dial in dials) / len(dials) < ink.shape[0] / 2
        return 0.5 + 0.05 * upside_down - 0.1 * mirror

    monkeypatch.setattr("backend.recognition.layout._scale_score", scale)
    photo = camera_photo(meter_face()).rotate(turn)
    assert detect_orientation(photo) == (-turn, False)


def test_unrelated_and_empty_photos_do_not_claim_an_orientation():
    noise = np.random.default_rng(3).normal(90, 25, (480, 640, 3)).clip(0, 255)
    for photo in (
        Image.new("RGB", (640, 480), (20, 20, 25)),
        Image.new("RGB", (20, 20)),
        Image.fromarray(noise.astype(np.uint8)),
    ):
        assert detect_orientation(photo) is None
        assert suggest_regions(photo) == ([], [])


def test_dials_without_a_register_still_show_which_way_is_up():
    face = meter_face()
    ImageDraw.Draw(face).rectangle((380, 180, 760, 430), fill=(215, 222, 215))
    assert detect_orientation(orient(camera_photo(face), 180)) == (-180, False)


def test_pointers_follow_the_remaining_tilt_of_the_register():
    for tilt in (-7, 8):
        photo = orient(camera_photo(meter_face()), tilt)
        dials = [area for area in suggest_regions(photo)[0] if area.kind == "dial"]
        assert len(dials) == 4
        assert all(abs((d.zero_degrees - tilt + 180) % 360 - 180) <= 1 for d in dials)
        assert read(photo) == "482.1384"


def test_pointers_that_sit_off_their_mark_follow_the_finer_dials(monkeypatch):
    # The pointers for 0.3016 with the first one eight degrees early.
    monkeypatch.setitem(globals(), "POINTERS", (100, 6, 58, 216))
    assert read(camera_photo(meter_face())) == "482.3016"


@pytest.mark.parametrize("tilt", [0, 3, 8])
def test_bright_red_pointers_with_a_wide_hub_are_read(tilt):
    assert read(orient(meter_face(), tilt)) == "482.1384"


@pytest.mark.parametrize("fraction", ["7283", "2999", "3001", "9998", "0002"])
def test_pointers_near_a_digit_are_settled_by_the_finer_dials(monkeypatch, fraction):
    # Every pointer but the finest sits a little off its mark.
    turned = [int(fraction) / 10 ** (3 - i) % 10 * 36 for i in range(4)]
    pointers = [a + b for a, b in zip(turned, (-8, 6, -5, 0), strict=True)]
    monkeypatch.setitem(globals(), "POINTERS", tuple(pointers))
    if fraction == "9998":
        # The last wheel turns before the first pointer reaches zero.
        monkeypatch.setitem(globals(), "READING", str(int(READING) + 1).zfill(len(READING)))
    assert read(camera_photo(meter_face())) == f"482.{fraction}"


def test_a_pointer_that_contradicts_the_finer_dials_gives_no_reading(monkeypatch):
    # The dial after it stands at five, so the second pointer cannot be on its mark.
    monkeypatch.setitem(globals(), "POINTERS", (270, 180, 180, 0))
    assert read(camera_photo(meter_face())) is None


def test_digits_of_a_tilted_register_are_read_upright(monkeypatch):
    # A seven that leans to the left looks like a one.
    monkeypatch.setitem(globals(), "READING", "17417")
    for tilt in (-9, 9):
        assert read(orient(camera_photo(meter_face()), tilt)) == "17417.1384"


def test_faint_marks_in_the_dark_beside_the_meter_are_not_digits():
    face = meter_face()
    pen = ImageDraw.Draw(face)
    pen.rectangle((380, 180, 760, 430), fill=(215, 222, 215))
    photo = Image.new("RGB", (1200, 1100), (48, 50, 52))
    photo.paste(face.crop((250, 100, 970, 820)), (240, 10))
    for i in range(5):
        wheel_digit(ImageDraw.Draw(photo), 3 + i, 430 + 60 * i, 1000)
    areas, _ = suggest_regions(photo)
    assert [area.kind for area in areas] == ["dial"] * 4


def test_a_meter_on_its_side_gives_no_areas():
    assert suggest_regions(orient(camera_photo(meter_face()), 87)) == ([], [])


def test_a_circle_without_a_hub_is_not_a_dial():
    face = Image.new("RGB", (960, 720), "white")
    pen = ImageDraw.Draw(face)
    pen.ellipse((400, 300, 520, 420), outline="black", width=3)
    pen.text((460, 360), "WG", font=ImageFont.load_default(size=44), fill="black", anchor="mm")
    assert find_dials(flatten(face)) == []


def test_a_turned_camera_keeps_reading_with_the_saved_areas():
    reference = camera_photo(meter_face())
    areas, _ = suggest_regions(reference)
    digits = tuple(area for area in areas if area.kind == "digit")
    for turn in (4, 90, 180):
        moved = reference.rotate(turn, resample=Image.Resampling.BICUBIC, translate=(15, -10))
        for saved, value in ((tuple(areas), "482.1384"), (digits, "482")):
            frame = Frame(
                "m", "c", 1, saved, moved, reference, (), datetime.now(UTC), None, None, True
            )
            assert analyze(frame).candidate_value == value
    # Without the meter in view there must be no value at all.
    elsewhere = Image.new("RGB", reference.size, (60, 60, 70))
    frame = Frame(
        "m", "c", 1, tuple(areas), elsewhere, reference, (), datetime.now(UTC), None, None, True
    )
    assert analyze(frame).candidate_value is None


def window(digit: int, *, bar: bool = False, frame: bool = False) -> Image.Image:
    tile = Image.new("RGB", (60, 74), (200, 205, 200))
    pen = ImageDraw.Draw(tile)
    if bar:
        pen.line((4, 5, 4, 69), fill=(10, 10, 10), width=5)
    if frame:
        pen.rectangle((4, 4, 55, 69), outline=(40, 40, 40), width=2)
    wheel_digit(pen, digit, 30, 37)
    return tile


def test_square_wheel_numerals_are_read_beside_bars_and_inside_frames():
    for digit in range(10):
        for tile in (window(digit), window(digit, bar=True), window(digit, frame=True)):
            assert read_wheel(tile, None) == digit


def test_unclear_wheels_do_not_produce_a_digit():
    blank = Image.new("RGB", (60, 74), (200, 205, 200))
    assert match_digit(blank) is None
    assert match_digit(Image.new("L", (8, 8))) is None
    assert read_wheel(blank, 4) == 4
    # Only the lower half of a numeral has rolled into view.
    rolling = Image.new("RGB", (60, 74), (200, 205, 200))
    rolling.paste(window(8).crop((0, 37, 60, 74)), (0, 0))
    assert read_wheel(rolling, None) is None


def test_contradicting_readers_withhold_the_digit(monkeypatch):
    from backend.recognition import glyphs

    monkeypatch.setattr(glyphs, "match_digit", lambda _image: (8, 0.01))
    tile = window(6)
    assert glyphs.read_wheel(tile, 6) is None
    assert glyphs.read_wheel(tile, 8) == 8
    assert glyphs.read_wheel(tile, None) is None


@pytest.mark.parametrize("rotation", [0, 90, 25])
def test_finds_the_round_outline_of_the_meter(rotation):
    image = camera_photo(meter_face())
    centres = [(560, 300), (830, 470), (750, 625), (585, 680), (415, 590)]
    turned = orient(image, rotation)
    a = radians(rotation)
    areas = []
    for x, y in centres:
        dx, dy = x - image.width / 2, y - image.height / 2
        left = dx * cos(a) - dy * sin(a) + turned.width / 2 - 70
        top = dx * sin(a) + dy * cos(a) + turned.height / 2 - 70
        areas.append(Area("a", "", round(left), round(top), 140, 140, "dial", 0))
    left, top, width, height = find_outline(turned, areas)
    # The meter was drawn with a diameter of 700 pixels.
    assert 660 < width < 760 and 660 < height < 760
    if not rotation:
        assert abs(left - 260) < 30 and abs(top - 110) < 30


@pytest.mark.parametrize("area", [(0, 0, 1200, 900), (600, 450, 1, 1)])
def test_reports_no_outline_without_room_for_a_rim(area):
    assert find_outline(meter_face(), [Area("a", "", *area, "digit", 0)]) is None


def test_reports_no_outline_without_a_round_rim():
    plain = Image.new("RGB", (1200, 900), (120, 125, 130))
    assert find_outline(plain, [Area("a", "", 415, 270, 290, 60, "digit", 0)]) is None
    pen = ImageDraw.Draw(plain)
    pen.rectangle((300, 200, 900, 700), fill=(215, 222, 215), outline=(20, 20, 20), width=6)
    assert find_outline(camera_photo(plain), [Area("a", "", 415, 270, 290, 60, "digit", 0)]) is None
    assert find_outline(camera_photo(meter_face()), []) is None
