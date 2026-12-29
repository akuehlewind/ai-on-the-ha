"""Synthetic coverage for the conservative pointer dial reader."""

from math import cos, radians, sin

import pytest
from PIL import Image, ImageDraw

from backend.recognition.dial import read_dial


def dial(angle: float, *, noise: bool = False, jpeg: bool = False) -> Image.Image:
    image = Image.new("RGB", (161, 161), "white")
    draw = ImageDraw.Draw(image)
    cx = cy = 80
    draw.ellipse((5, 5, 155, 155), outline=(80, 80, 80), width=2)
    for index in range(10):
        tick = radians(index * 36)
        draw.line(
            (cx + sin(tick) * 62, cy - cos(tick) * 62, cx + sin(tick) * 69, cy - cos(tick) * 69),
            fill=(40, 40, 40),
            width=2,
        )
    direction = radians(angle)
    draw.line(
        (cx, cy, cx + sin(direction) * 69, cy - cos(direction) * 69),
        fill=(220, 20, 25),
        width=5,
    )
    draw.ellipse((cx - 5, cy - 5, cx + 5, cy + 5), fill=(220, 20, 25))
    if noise:
        for x in range(15, 146, 9):
            draw.point((x, 30), fill=(230, 30, 30))
            draw.point((x, 130), fill=(230, 30, 30))
    if jpeg:
        import io

        stream = io.BytesIO()
        image.save(stream, format="JPEG", quality=62)
        stream.seek(0)
        image = Image.open(stream).convert("RGB")
    return image


@pytest.mark.parametrize("value", range(10))
def test_reads_positions_across_full_rotation(value: int) -> None:
    assert read_dial(dial(value * 36 + 8, jpeg=True), 0, True) == value


def test_zero_offset_and_counterclockwise_direction() -> None:
    assert read_dial(dial(135), 18, True) == 3
    assert read_dial(dial(261), 18, False) == 3


def test_reads_ticks_and_rejects_insufficient_or_ambiguous_evidence() -> None:
    assert read_dial(dial(18), 0, True) == 0
    assert read_dial(dial(350), 0, True) == 9
    for angle, expected in ((0, 0), (1, 0), (36, 1), (359, 0)):
        assert read_dial(dial(angle), 0, True) == expected
    blank = Image.new("RGB", (161, 161), "white")
    assert read_dial(blank, 0, True) is None
    two_needles = dial(8)
    draw = ImageDraw.Draw(two_needles)
    draw.line((80, 80, 80, 149), fill=(220, 20, 25), width=5)
    assert read_dial(two_needles, 0, True) is None


def test_ignores_scattered_red_noise() -> None:
    assert read_dial(dial(80, noise=True, jpeg=True), 0, True) == 2


def test_dark_pointer_under_tinted_light_and_at_a_tick():
    for angle, expected in ((19, 0), (89, 2), (143, 4)):
        image = dial(angle)
        rgb = image.load()
        for y in range(image.height):
            for x in range(image.width):
                red, green, blue = rgb[x, y]
                rgb[x, y] = (60, 53, 74) if red > green else (red // 2, green // 2, blue // 2 + 20)
        assert read_dial(image, 0, True) == expected


def test_carry_uses_next_pointer_and_wraps_at_zero():
    from backend.recognition.dial import dial_digit

    assert dial_digit(358, 0, True, 20) == 0
    assert dial_digit(2, 0, True, 340) == 9
    assert dial_digit(179, 0, True, 74) == 5
    assert dial_digit(140, 0, True, 180) == 3
    # A pointer that sits seven degrees early still belongs to the next digit.
    assert dial_digit(101, 0, True, 7) == 3
    assert dial_digit(101, 0, True, 330) == 2


def test_symmetric_hub_without_a_needle_is_unreadable():
    from backend.recognition.dial import pointer_angle

    image = Image.new("RGB", (96, 96), "white")
    pen = ImageDraw.Draw(image)
    pen.ellipse((32, 32, 63, 63), fill="black")
    assert pointer_angle(image) is None
    pen.line((47, 16, 47, 80), fill="black", width=5)
    assert pointer_angle(image) is None
    assert read_dial(image, 0, "yes") is None


def test_dial_proposals_require_a_central_needle():
    from pathlib import Path

    from backend.recognition.dial import dial_proposals

    with Image.open(Path(__file__).parent / "fixtures" / "printed-meter-face.png") as face:
        candidates = dial_proposals(face)
    expected = [(146, 350, 72), (236, 386, 180), (334, 356, 49), (382, 276, 215)]
    assert len(candidates) == len(expected)
    for (x, y, angle), (left, top, right, bottom, measured) in zip(
        expected, sorted(candidates), strict=True
    ):
        assert abs((left + right) / 2 - x) <= 6
        assert abs((top + bottom) / 2 - y) <= 6
        assert abs(measured - angle) <= 6
    assert dial_proposals(Image.new("L", (12, 12))) == []
    assert dial_proposals(Image.new("L", (250, 250))) == []
