"""Camera regressions from two captures of the same printed test face."""

import subprocess
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageOps

from backend.recognition.alignment import Area
from backend.recognition.analysis import Frame, analyze
from backend.recognition.dial import dial_digit, pointer_angle
from backend.recognition.templates import read_digit, read_printed_digit, split_wheel, wheel_samples
from tests.glyph_fixtures import glyph


def test_this_file_loads_without_pytest():
    # The release reads the printed meter inside the published image, which has no pytest.
    code = "import sys; sys.modules['pytest'] = None; import tests.test_meter_photo"
    root = Path(__file__).parent.parent
    result = subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_printed_meter_under_two_lighting_conditions():
    sizes = [
        (73, 86),
        (56, 84),
        (69, 85),
        (76, 101),
        (81, 102),
        (204, 204),
        (207, 207),
        (219, 219),
        (196, 196),
    ]
    sheet = Image.open(Path(__file__).parent / "fixtures" / "printed-meter-regions.png")
    h = sheet.height // 2
    reference = sheet.crop((0, 0, sheet.width, h))
    current = sheet.crop((0, h, sheet.width, 2 * h))
    areas = []
    x = 0
    for i, (w, height) in enumerate(sizes):
        if i < 5:
            areas.append(Area(str(i), str(i), x, 0, w, height, "digit", 4 - i))
        x += w
    frame = Frame(
        "meter", "photo", 1, tuple(areas), current, reference, (), datetime.now(UTC), None, None
    )
    assert analyze(frame).candidate_value == "5301"
    for photo in (reference, current):
        offset = sum(w for w, _ in sizes[:5])
        phases = []
        for w, height in sizes[5:]:
            angle = pointer_angle(photo.crop((offset, 0, offset + w, height)))
            assert angle is not None
            phases.append(angle)
            offset += w
        assert [dial_digit(a, 0, True, b) for a, b in zip(phases, phases[1:] + [None])] == [
            6,
            1,
            5,
            2,
        ]

    # An unmarked reference cannot supply a missing digit on a washed-out frame.
    blank = Image.new("L", reference.size, 255)
    assert analyze(replace(frame, image=blank)).candidate_value is None
    assert analyze(replace(frame, reference=blank, image=blank.copy())).candidate_value is None


def test_visible_wheel_transition_is_unreadable_in_the_full_pipeline():
    first = glyph("9")
    current = first.copy()
    current.paste(first, (0, -28))
    current.paste(glyph("0"), (0, 28))
    assert split_wheel(ImageOps.invert(current))
    area = Area("digit", "ones", 0, 0, *first.size, "digit", 0)
    frame = Frame("meter", "photo", 1, (area,), current, first, (), datetime.now(UTC), None, None)
    result = analyze(frame)
    assert result.candidate_value is None
    assert "between digits" in result.regions[0].guidance


def test_invalid_or_tiny_templates_are_never_used():
    icon = Image.new("RGB", (4, 4))
    assert wheel_samples(icon, 3) == []
    assert read_printed_digit(icon) is None
    assert read_digit(glyph("3"), [(20, b"invalid")]) is None


def test_defocused_wheels_read_complete_glyphs_without_reference_training():
    # Five proposed wheel windows from a soft-focus camera capture.
    sizes = [(62, 71), (72, 82), (80, 85), (74, 84), (77, 100)]
    with Image.open(Path(__file__).parent / "fixtures" / "defocused-wheel-regions.png") as strip:
        x = 0
        readings = []
        for width, height in sizes:
            crop = strip.crop((x, 0, x + width, height))
            assert not split_wheel(crop)
            readings.append(read_printed_digit(crop))
            x += width
    assert readings == [0, 5, 3, 0, 1]


def test_thin_stem_on_defocused_wheel_is_read_without_reference_training():
    # Re-detected wheel windows from a soft-focus capture. The last numeral
    # has a particularly thin stem and a wide foot.
    sizes = [(72, 85), (74, 82), (79, 79), (72, 82), (74, 100)]
    with Image.open(Path(__file__).parent / "fixtures" / "thin-stroke-wheel-regions.png") as strip:
        x = 0
        readings = []
        for width, height in sizes:
            crop = strip.crop((x, 0, x + width, height))
            assert not split_wheel(crop)
            readings.append(read_printed_digit(crop))
            x += width
    assert readings == [0, 5, 3, 0, 1]


def test_defocused_non_digit_marks_remain_unreadable():
    blank = Image.new("L", (74, 100), 112)
    cross = blank.copy()
    draw = ImageDraw.Draw(cross)
    draw.line((37, 20, 37, 83), fill=45, width=4)
    draw.line((27, 50, 48, 50), fill=45, width=4)
    assert read_printed_digit(blank) is None
    assert read_printed_digit(cross.filter(ImageFilter.GaussianBlur(2.5))) is None
