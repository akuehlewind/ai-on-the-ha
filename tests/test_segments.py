from io import BytesIO

import pytest
from PIL import Image, ImageDraw

from backend.recognition.segments import read_segments

PATTERNS = {
    0: "abcdef",
    1: "bc",
    2: "abged",
    3: "abgcd",
    4: "fgbc",
    5: "afgcd",
    6: "afgecd",
    7: "abc",
    8: "abcdefg",
    9: "abfgcd",
}


def make_jpeg(digit: int | None, inverted: bool) -> Image.Image:
    background, foreground = (15, 245) if inverted else (245, 15)
    image = Image.new("L", (100, 160), background)
    draw = ImageDraw.Draw(image)
    boxes = {
        "a": (30, 12, 70, 26),
        "b": (72, 22, 86, 66),
        "c": (72, 94, 86, 138),
        "d": (30, 134, 70, 148),
        "e": (14, 94, 28, 138),
        "f": (14, 22, 28, 66),
        "g": (30, 73, 70, 87),
    }
    if digit is not None:
        for segment in PATTERNS[digit]:
            draw.rectangle(boxes[segment], fill=foreground)
    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=95)
    buffer.seek(0)
    return Image.open(buffer).copy()


@pytest.mark.parametrize("inverted", [False, True])
@pytest.mark.parametrize("digit", range(10))
def test_reads_each_digit_from_jpeg(digit: int, inverted: bool) -> None:
    assert read_segments(make_jpeg(digit, inverted)) == digit


@pytest.mark.parametrize("inverted", [False, True])
def test_rejects_blank_jpeg(inverted: bool) -> None:
    assert read_segments(make_jpeg(None, inverted)) is None


def test_rejects_unclear_cell() -> None:
    assert read_segments(Image.new("L", (100, 160), 255)) is None
