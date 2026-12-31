from io import BytesIO

import pytest
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from backend.recognition.glyphs import read_wheel
from backend.recognition.templates import read_digit, read_printed_digit, signature


def glyph(digit: str) -> Image.Image:
    image = Image.new("RGB", (40, 56), "white")
    ImageDraw.Draw(image).text((12, 7), digit, fill="black", font=ImageFont.load_default(size=38))
    stream = BytesIO()
    image.save(stream, format="JPEG", quality=95)
    stream.seek(0)
    return Image.open(stream).copy()


def templates() -> list[tuple[int, bytes]]:
    return [
        (digit, feature)
        for digit in range(10)
        if (feature := signature(glyph(str(digit)))) is not None
    ]


def test_jpeg_glyphs_match_their_labeled_templates():
    samples = templates()
    assert len(samples) == 10
    for digit in range(10):
        assert read_digit(glyph(str(digit)), samples) == digit


def test_blank_and_low_contrast_crops_have_no_signature():
    blank = Image.new("RGB", (40, 56), "white")
    low_contrast = Image.new("RGB", (40, 56), (220, 220, 220))
    ImageDraw.Draw(low_contrast).text((12, 7), "8", fill=(205, 205, 205))
    assert signature(blank) is None
    assert signature(low_contrast) is None
    assert read_digit(blank, templates()) is None


def test_unknown_shape_is_not_forced_to_a_known_digit():
    unknown = Image.new("RGB", (40, 56), "white")
    draw = ImageDraw.Draw(unknown)
    draw.polygon(
        [(3, 5), (35, 18), (5, 28), (37, 49), (30, 52), (2, 20), (31, 10), (4, 12)], fill="black"
    )
    assert read_digit(unknown, templates()) is None


def test_equal_nearest_labels_are_ambiguous():
    image = glyph("3")
    feature = signature(image)
    assert feature is not None
    assert read_digit(image, [(3, feature), (8, feature)]) is None


def test_single_known_label_requires_a_very_close_match():
    feature = signature(glyph("4"))
    assert feature is not None
    assert read_digit(glyph("4"), [(4, feature)]) == 4
    assert read_digit(glyph("9"), [(4, feature)]) is None


def test_missing_digit_is_not_guessed_from_other_glyphs():
    known = templates()
    for digit in range(10):
        remaining = [pair for pair in known if pair[0] != digit]
        assert read_digit(glyph(str(digit)), remaining) is None


def test_reference_match_follows_visible_ink_and_rejects_split_wheels():
    from PIL import ImageEnhance

    from backend.recognition.templates import matches_reference_glyph, split_wheel

    for n in range(10):
        first, second = glyph(str(n)), glyph(str((n + 1) % 10))
        assert not split_wheel(first)
        assert matches_reference_glyph(first, ImageEnhance.Brightness(first).enhance(0.8))
        assert not matches_reference_glyph(first, second)
        partial = Image.new("RGB", first.size)
        half = first.height // 2
        partial.paste(first, (0, -half))
        partial.paste(second, (0, half))
        assert split_wheel(partial)
        assert not matches_reference_glyph(first, partial)
    assert not matches_reference_glyph(first, Image.new("RGB", first.size, "white"))


@pytest.mark.parametrize(("frame", "blur"), ((9, 3), (9, 4), (12, 3)))
def test_a_wide_blurred_frame_is_not_taken_for_a_zero(frame, blur):
    for digit in range(10):
        window = Image.new("L", (76, 102), 100)
        pen = ImageDraw.Draw(window)
        pen.rectangle((frame, frame, 75 - frame, 101 - frame), fill=226)
        font = ImageFont.load_default(size=62)
        pen.text((38, 51), str(digit), font=font, fill=30, anchor="mm")
        photo = window.filter(ImageFilter.GaussianBlur(blur))
        assert read_wheel(photo, read_printed_digit(photo)) == digit
